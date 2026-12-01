"""Inspect a saved backtest quarter using the exact fit and verified input snapshot."""
import json
from math import isclose
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
from pydantic import AwareDatetime, BaseModel, ConfigDict, TypeAdapter

from forecasts.config import PRICE_FEATURES, RunConfig
from forecasts.evaluation.backtest import FitRecord
from forecasts.evaluation.contracts import Predictions, ScoredPredictions
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions, latest_versions, read_prices
from forecasts.inputs.snapshot import read_local
from forecasts.model.features import select_observations
from forecasts.model.price_features import DeliveryQuarters, assemble_lag_features, match_lags
from forecasts.model.tables import Features
from forecasts.model.training import training_window_labels
from forecasts.model.window import TrainingWindow
from forecasts.provenance import digest


class PriceRevision(BaseModel):
    """One physical price observation and its publication-time evidence."""

    model_config = ConfigDict(strict=True, extra="forbid")
    valid_utc: AwareDatetime
    price_eur_mwh: float
    version_id: str
    raw_key: str
    timing_evidence: str
    source_update_utc: AwareDatetime | None
    retrieved_at_utc: AwareDatetime | None


class LagRevision(PriceRevision):
    lag_days: int


class TrainingLabel(BaseModel):
    first_fit_using_quarter: date
    label_cutoff_utc: AwareDatetime
    revision: PriceRevision


class ForecastQuarterTrace(BaseModel):
    """Saved model inputs, forecast, fit identity and source evidence for one scored quarter."""

    delivery_utc: AwareDatetime
    information_cutoff_utc: AwareDatetime
    snapshot_id: str
    training_window: TrainingWindow
    fit_label_cutoff_utc: AwareDatetime
    training_rows: int
    model_file: str
    model_sha256: str
    model_inputs: dict[str, int | float | None]
    forecast_eur_mwh: dict[str, float]
    lag_revisions: list[LagRevision]
    scoring_truth: PriceRevision
    later_training_label: TrainingLabel | None


def _quarter(path: Path, delivery_utc: datetime) -> pl.DataFrame:
    rows = pl.scan_parquet(path).filter(pl.col("delivery_utc") == delivery_utc).collect()
    if rows.height != 1:
        raise ValueError(f"{path.name} has {rows.height} rows for {delivery_utc.isoformat()}, expected one")
    return rows


def inspect_forecast_quarter(output: Path, snapshot: Path, delivery_utc: datetime) -> ForecastQuarterTrace:
    """Follow saved rows and resolve source revisions under the historical selection policy."""
    if delivery_utc.utcoffset() is None:
        raise ValueError("Specify a physical quarter with a UTC offset")
    delivery_utc = delivery_utc.astimezone(UTC)
    config = RunConfig.from_dict(json.loads((output / "config.json").read_text()))
    manifest, tables = read_local(snapshot)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Quarter trace requires the snapshot used by this backtest")
    prices = read_prices(tables["prices"])
    forecast = Predictions.validate(_quarter(output / "evaluation_predictions.parquet", delivery_utc))
    scored = ScoredPredictions.validate(_quarter(output / "predictions.parquet", delivery_utc))
    if not scored.select(forecast.columns).equals(forecast):
        raise ValueError("Scored row differs from the saved forecast")
    features = Features.validate(_quarter(output / "features.parquet", delivery_utc))
    row = forecast.row(0, named=True)
    day = row["delivery_date"]
    fit_day = row["fold"]
    selected_model = row["selected_model"]
    fits = TypeAdapter(list[FitRecord]).validate_json((output / "fit_diagnostics.json").read_bytes(), strict=True)
    fit, = [f for f in fits if f["first_delivery_day"] == fit_day.isoformat()]
    model_file = Path("models") / fit_day.isoformat() / f"{selected_model}.cbm"
    model_hash = fit["files_sha256"][model_file.name]
    if digest(output / model_file) != model_hash:
        raise ValueError(f"Saved fit checksum mismatch: {model_file}")

    grid = DeliveryQuarters.validate(features.select("delivery_utc", "information_cutoff_utc"))
    revisions = select_observations(prices, grid, require_complete=True)
    matches = match_lags(revisions, grid)
    price_features = assemble_lag_features(revisions, grid, matches)
    # Daily means may differ in their final floating-point bits across Polars worker counts.
    for name in PRICE_FEATURES:
        saved, replayed = features[name].item(), price_features[name].item()
        if saved != replayed and (saved is None or replayed is None or not isclose(saved, replayed, rel_tol=1e-12, abs_tol=1e-12)):
            raise ValueError(f"{name} for {delivery_utc} differs from the verified input snapshot")
    lags = matches.drop("delivery_utc").join(
        revisions.select("version_id", "valid_utc", "timing_evidence", "source_update_utc", "retrieved_at_utc"),
        on=["valid_utc", "version_id"], validate="m:1", maintain_order="left")
    quarter_versions = PriceVersions.validate(prices.filter(pl.col("valid_utc") == delivery_utc))
    truth = latest_versions(quarter_versions).row(0, named=True)
    if truth["price_eur_mwh"] != scored["target"].item():
        raise ValueError("Scoring target differs from the retained snapshot revision")

    first_later_fit = min((date.fromisoformat(f["first_delivery_day"]) for f in fits
                           if f["first_delivery_day"] > day.isoformat()), default=None)
    label = None
    if first_later_fit is not None:
        window = TrainingWindow(start=config.train_start, end_exclusive=first_later_fit)
        labels = training_window_labels(prices, window)
        evidence = labels.filter(pl.col("valid_utc") == delivery_utc).row(0, named=True)
        label = TrainingLabel(first_fit_using_quarter=first_later_fit, label_cutoff_utc=window.label_cutoff_utc,
                              revision=PriceRevision.model_validate(evidence))

    return ForecastQuarterTrace(
        delivery_utc=delivery_utc, information_cutoff_utc=features["information_cutoff_utc"].item(),
        snapshot_id=config.snapshot_id, training_window=TrainingWindow(start=config.train_start, end_exclusive=fit_day),
        fit_label_cutoff_utc=datetime.fromisoformat(fit["fit_cutoff"]), training_rows=fit["training_rows"],
        model_file=str(model_file), model_sha256=model_hash,
        model_inputs=features.select(config.features[selected_model]).row(0, named=True),
        forecast_eur_mwh={str(q): row[f"{selected_model}_q{q}"] for q in config.quantiles},
        lag_revisions=[LagRevision.model_validate(revision) for revision in lags.to_dicts()],
        scoring_truth=PriceRevision.model_validate(truth), later_training_label=label)


def trace_as_json(output: Path, snapshot: Path, delivery_utc: datetime) -> Report:
    """Return a native JSON dataset preview of the saved quarter and its evidence."""
    return inspect_forecast_quarter(output, snapshot, delivery_utc).model_dump(mode="json")
