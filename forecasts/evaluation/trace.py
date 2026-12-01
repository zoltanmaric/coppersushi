"""Inspect a saved backtest quarter using the exact fit and verified input snapshot."""
from math import isclose
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
from pandera.typing.polars import DataFrame
from pydantic import AwareDatetime, BaseModel, ConfigDict

from forecasts.config import PRICE_FEATURES
from forecasts.evaluation.fit_dataset import FitBundleDataset
from forecasts.evaluation.contracts import Predictions, ScoredPredictions
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions, latest_versions, read_prices
from forecasts.inputs.snapshot import read_local
from forecasts.model.features import select_observations
from forecasts.model.price_features import DeliveryQuarters, LagRevisions, assemble_lag_features, match_lags
from forecasts.model.tables import Features, TrainingRows
from forecasts.model.training import training_window_labels
from forecasts.model.window import TrainingWindow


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


def _quarter(path: Path, delivery_utc: datetime, key: str = "delivery_utc") -> pl.DataFrame:
    rows = pl.scan_parquet(path).filter(pl.col(key) == delivery_utc).collect()
    if rows.height != 1:
        raise ValueError(f"{path.name} has {rows.height} rows for {delivery_utc.isoformat()}, expected one")
    return rows


def _lag_evidence(output: Path, features: DataFrame[Features], prices: DataFrame[PriceVersions]) -> list[LagRevision]:
    """Cross-check the revisions actually used against independent snapshot selection."""
    quarter = features["delivery_utc"].item()
    day = features["delivery_date"].item()
    deadline = features["information_cutoff_utc"].item()
    at_cutoff = (pl.col("delivery_date") == day) & (pl.col("information_cutoff_utc") == deadline)
    grid = DeliveryQuarters.validate(features.select("delivery_utc", "information_cutoff_utc"))

    selected = PriceVersions.validate(pl.scan_parquet(output / "selected_price_revisions.parquet")
                                      .filter(at_cutoff).drop("delivery_date", "information_cutoff_utc").collect())
    replayed = select_observations(prices, grid, require_complete=True)
    if not selected.select(replayed.columns).sort("valid_utc").equals(replayed.sort("valid_utc")):
        raise ValueError(f"Selected price revisions for {day} at {deadline} differ from the input snapshot")

    matches = LagRevisions.validate(pl.scan_parquet(output / "lag_revisions.parquet")
                                    .filter(at_cutoff & (pl.col("delivery_utc") == quarter))
                                    .drop("delivery_date", "information_cutoff_utc").collect())
    expected = match_lags(selected, grid)
    order = ["lag_days", "valid_utc"]
    if not matches.select(expected.columns).sort(order).equals(expected.sort(order)):
        raise ValueError(f"Saved lag revisions for {quarter} differ from their eligible source revisions")
    price_features = assemble_lag_features(selected, grid, matches)
    # Parallel reductions can change the last floating-point bits of a daily mean.
    for name in PRICE_FEATURES:
        saved, replayed_price = features[name].item(), price_features[name].item()
        if saved != replayed_price and (saved is None or replayed_price is None
                                       or not isclose(saved, replayed_price, rel_tol=1e-12, abs_tol=1e-12)):
            raise ValueError(f"{name} for {quarter} differs from its stored source revisions")
    evidence = matches.drop("delivery_utc").join(
        selected.select("version_id", "valid_utc", "timing_evidence", "source_update_utc", "retrieved_at_utc"),
        on=["valid_utc", "version_id"], validate="m:1", maintain_order="left")
    return [LagRevision.model_validate(revision) for revision in evidence.to_dicts()]


def _training_label(output: Path, window: TrainingWindow, features: DataFrame[Features],
                    prices: DataFrame[PriceVersions]) -> TrainingLabel:
    """Follow a retained training example to the label selection used for that fit."""
    quarter = features["delivery_utc"].item()
    partition = f"{window.end_exclusive.isoformat()}.parquet"
    training = TrainingRows.validate(_quarter(output / "training_rows" / partition, quarter))
    label = PriceVersions.validate(_quarter(output / "fit_labels" / partition, quarter, "valid_utc"))
    expected = training_window_labels(prices, window).filter(pl.col("valid_utc") == quarter)
    if not label.select(expected.columns).equals(expected):
        raise ValueError(f"Saved label for {quarter} differs from the snapshot at fit cutoff {window.label_cutoff_utc}")
    if not training.select(features.columns).equals(features) or training["target"].item() != label["price_eur_mwh"].item():
        raise ValueError(f"Training example for {quarter} differs from the saved model inputs or eligible label")
    return TrainingLabel(first_fit_using_quarter=window.end_exclusive, label_cutoff_utc=window.label_cutoff_utc,
                         revision=PriceRevision.model_validate(label.row(0, named=True)))


def inspect_forecast_quarter(output: Path, snapshot: Path, delivery_utc: datetime) -> ForecastQuarterTrace:
    """Read the actual forecast, model inputs and training partitions for one scored quarter."""
    if delivery_utc.utcoffset() is None:
        raise ValueError("Specify a physical quarter with a UTC offset")
    delivery_utc = delivery_utc.astimezone(UTC)
    bundle = FitBundleDataset(filepath=output).load()
    config = bundle.config
    manifest, tables = read_local(snapshot)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Quarter trace requires the snapshot used by this backtest")
    prices = read_prices(tables["prices"])
    forecast = Predictions.validate(_quarter(output / "evaluation_predictions.parquet", delivery_utc))
    scored = ScoredPredictions.validate(_quarter(output / "predictions.parquet", delivery_utc))
    if not scored.select(forecast.columns).equals(forecast):
        raise ValueError("Scored row differs from the saved forecast")
    features = Features.validate(_quarter(output / "forecast_quarters.parquet", delivery_utc))
    shared = Features.validate(_quarter(output / "features.parquet", delivery_utc))
    if not features.select(shared.columns).equals(shared):
        raise ValueError(f"Inference inputs for {delivery_utc} differ from the shared feature table")
    row = forecast.row(0, named=True)
    day = row["delivery_date"]
    fit_day = row["fold"]
    fit = bundle.fits[fit_day].record
    if not fit_day <= day < fit.end_exclusive:
        raise ValueError(f"Fit {fit_day} did not serve delivery day {day}")
    selected_model = row["selected_model"]
    model_file = Path("models") / fit_day.isoformat() / f"{selected_model}.cbm"

    quarter_versions = PriceVersions.validate(prices.filter(pl.col("valid_utc") == delivery_utc))
    truth = latest_versions(quarter_versions).row(0, named=True)
    if truth["price_eur_mwh"] != scored["target"].item():
        raise ValueError("Scoring target differs from the retained snapshot revision")
    next_fit = min((effective for effective in bundle.fits if effective > day), default=None)
    label = None
    if next_fit is not None:
        label = _training_label(output, TrainingWindow(start=config.train_start, end_exclusive=next_fit), features, prices)

    return ForecastQuarterTrace(
        delivery_utc=delivery_utc, information_cutoff_utc=features["information_cutoff_utc"].item(),
        snapshot_id=config.snapshot_id, training_window=TrainingWindow(start=config.train_start, end_exclusive=fit_day),
        fit_label_cutoff_utc=fit.fit_cutoff, training_rows=fit.training_rows,
        model_file=str(model_file), model_sha256=fit.files_sha256[model_file.name],
        model_inputs=features.select(config.features[selected_model]).row(0, named=True),
        forecast_eur_mwh={str(q): row[f"{selected_model}_q{q}"] for q in config.quantiles},
        lag_revisions=_lag_evidence(output, features, prices),
        scoring_truth=PriceRevision.model_validate(truth), later_training_label=label)


def trace_as_json(output: Path, snapshot: Path, delivery_utc: datetime) -> Report:
    """Return a native JSON dataset preview of the saved quarter and its evidence."""
    return inspect_forecast_quarter(output, snapshot, delivery_utc).model_dump(mode="json")
