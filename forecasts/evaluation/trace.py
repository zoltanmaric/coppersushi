"""Trace one delivery interval to its model version, price revisions and evaluation actual."""
from math import isclose
from datetime import UTC, date, datetime
from pathlib import Path

from kedro.pipeline import Node, Pipeline
from kedro_datasets.json import JSONDataset
import polars as pl
from pandera.typing.polars import DataFrame
from pydantic import AwareDatetime, BaseModel, ConfigDict

from forecasts.catalog import forecast_catalog
from forecasts.model.version import PRICE_MODEL
from forecasts.config import PRICE_FEATURES
from forecasts.training.fit_records import FitBundle
from forecasts.training.fit_records import TRAIN_MODEL_VERSIONS_NAMESPACE, TrainingPriceActualsByWindow, TrainingExamplesByWindow
from forecasts.evaluation.forecast_pipeline import FORECAST_DAY_AHEAD_PRICES_NAMESPACE
from forecasts.evaluation.score_pipeline import EVALUATE_FORECASTS_NAMESPACE
from forecasts.inference.contracts import VersionedPredictions
from forecasts.evaluation.contracts import ForecastsWithActuals
from forecasts.inputs.prices import PriceVersions, latest_versions
from forecasts.model.features import select_observations
from forecasts.model.price_features import CutoffLagRevisions, CutoffPriceRevisions, DeliveryQuarters, LagRevisions, assemble_lag_features, match_lags
from forecasts.model.tables import Features, TrainingRows
from forecasts.training.fit import select_price_actuals_at_cutoff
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


class TrainingPriceActual(BaseModel):
    first_training_window_end: date
    label_cutoff_utc: AwareDatetime
    revision: PriceRevision


class ForecastTrace(BaseModel):
    """Saved inputs, model version, forecast and price actual for one delivery interval."""

    delivery_utc: AwareDatetime
    information_cutoff_utc: AwareDatetime
    snapshot_id: str
    training_window: TrainingWindow
    training_price_cutoff_utc: AwareDatetime
    training_rows: int
    model_version_id: str
    model_file: str
    model_sha256: str
    model_inputs: dict[str, int | float | None]
    forecast_eur_mwh: dict[str, float]
    lag_revisions: list[LagRevision]
    evaluation_price_actual: PriceRevision
    later_training_price_actual: TrainingPriceActual | None


def _quarter(table: pl.DataFrame, delivery_utc: datetime, key: str = "delivery_utc") -> pl.DataFrame:
    rows = table.filter(pl.col(key) == delivery_utc)
    if rows.height != 1:
        raise ValueError(f"Found {rows.height} rows for {delivery_utc.isoformat()}, expected one")
    return rows


def _lag_evidence(selections: DataFrame[CutoffPriceRevisions], lag_matches: DataFrame[CutoffLagRevisions],
                  features: DataFrame[Features], prices: DataFrame[PriceVersions]) -> list[LagRevision]:
    """Cross-check the revisions actually used against independent snapshot selection."""
    quarter = features["delivery_utc"].item()
    day = features["delivery_date"].item()
    deadline = features["information_cutoff_utc"].item()
    at_cutoff = (pl.col("delivery_date") == day) & (pl.col("information_cutoff_utc") == deadline)
    grid = DeliveryQuarters.validate(features.select("delivery_utc", "information_cutoff_utc"))

    selected = PriceVersions.validate(selections.filter(at_cutoff).drop("delivery_date", "information_cutoff_utc"))
    replayed = select_observations(prices, grid, require_complete=True)
    if not selected.select(replayed.columns).sort("valid_utc").equals(replayed.sort("valid_utc")):
        raise ValueError(f"Selected price revisions for {day} at {deadline} differ from the input snapshot")

    matches = LagRevisions.validate(lag_matches.filter(at_cutoff & (pl.col("delivery_utc") == quarter))
                                    .drop("delivery_date", "information_cutoff_utc"))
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


def _training_price_actual(examples: TrainingExamplesByWindow, labels: TrainingPriceActualsByWindow, window: TrainingWindow, features: DataFrame[Features],
                    prices: DataFrame[PriceVersions]) -> TrainingPriceActual:
    """Follow a retained training example to the label selection used for that fit."""
    quarter = features["delivery_utc"].item()
    partition = window.end_exclusive.isoformat()
    training = TrainingRows.validate(_quarter(examples[partition](), quarter))
    label = PriceVersions.validate(_quarter(labels[partition](), quarter, "valid_utc"))
    expected = select_price_actuals_at_cutoff(prices, window).filter(pl.col("valid_utc") == quarter)
    if not label.select(expected.columns).equals(expected):
        raise ValueError(f"Saved label for {quarter} differs from the snapshot at fit cutoff {window.label_cutoff_utc}")
    if not training.select(features.columns).equals(features) or training["target"].item() != label["price_eur_mwh"].item():
        raise ValueError(f"Training example for {quarter} differs from the saved model inputs or eligible label")
    return TrainingPriceActual(first_training_window_end=window.end_exclusive, label_cutoff_utc=window.label_cutoff_utc,
                         revision=PriceRevision.model_validate(label.row(0, named=True)))


def trace_delivery_interval(delivery_utc: datetime, bundle: FitBundle, prices: DataFrame[PriceVersions],
                  forecasts: DataFrame[VersionedPredictions], forecasts_with_actuals: DataFrame[ForecastsWithActuals],
                  forecast_inputs: DataFrame[Features], shared_features: DataFrame[Features],
                  selected: DataFrame[CutoffPriceRevisions], lags: DataFrame[CutoffLagRevisions],
                  labels: TrainingPriceActualsByWindow, examples: TrainingExamplesByWindow) -> ForecastTrace:
    """Read the actual forecast, model inputs and training partitions for one scored quarter."""
    if delivery_utc.utcoffset() is None:
        raise ValueError("Specify a physical quarter with a UTC offset")
    delivery_utc = delivery_utc.astimezone(UTC)
    config = bundle.config
    forecast = VersionedPredictions.validate(_quarter(forecasts, delivery_utc))
    scored = ForecastsWithActuals.validate(_quarter(forecasts_with_actuals, delivery_utc))
    if not scored.select(forecast.columns).equals(forecast):
        raise ValueError("Scored row differs from the saved forecast")
    features = Features.validate(_quarter(forecast_inputs, delivery_utc))
    shared = Features.validate(_quarter(shared_features, delivery_utc))
    if not features.select(shared.columns).equals(shared):
        raise ValueError(f"Inference inputs for {delivery_utc} differ from the shared feature table")
    row = forecast.row(0, named=True)
    day = row["delivery_date"]
    fit_day = row["fold"]
    fit = bundle.serving_fit(day, fit_day, row["model_version_id"]).record
    selected_model = config.model_method if row["selected_model"] == PRICE_MODEL else "reference"
    model_file = Path("models") / fit_day.isoformat() / f"{selected_model}.cbm"

    quarter_versions = PriceVersions.validate(prices.filter(pl.col("valid_utc") == delivery_utc))
    truth = latest_versions(quarter_versions).row(0, named=True)
    if truth["price_eur_mwh"] != scored["target"].item():
        raise ValueError("Scoring target differs from the retained snapshot revision")
    next_fit = min((effective for effective in bundle.fits if effective > day), default=None)
    label = None
    if next_fit is not None:
        label = _training_price_actual(examples, labels, TrainingWindow(start=config.train_start, end_exclusive=next_fit), features, prices)

    return ForecastTrace(
        delivery_utc=delivery_utc, information_cutoff_utc=features["information_cutoff_utc"].item(),
        snapshot_id=config.snapshot_id, training_window=TrainingWindow(start=config.train_start, end_exclusive=fit_day),
        training_price_cutoff_utc=fit.fit_cutoff, training_rows=fit.training_rows,
        model_version_id=fit.model_version_id, model_file=str(model_file), model_sha256=fit.files_sha256[model_file.name],
        model_inputs=features.select(config.features[selected_model]).row(0, named=True),
        forecast_eur_mwh={str(q): row[f"{selected_model}_q{q}"] for q in config.quantiles},
        lag_revisions=_lag_evidence(selected, lags, features, prices),
        evaluation_price_actual=PriceRevision.model_validate(truth), later_training_price_actual=label)


class ForecastTraceDataset(JSONDataset):
    """Serialize the evidence for one forecast interval."""

    def save(self, data: ForecastTrace) -> None:
        super().save(data.model_dump(mode="json"))


def inspect_delivery_interval() -> Pipeline:
    return Pipeline([Node(trace_delivery_interval, {
        "delivery_utc": "params:delivery_utc",
        "bundle": "recorded_model_versions",
        "prices": "recorded_price_snapshot",
        "forecasts": "backtest.day_ahead_forecasts",
        "forecasts_with_actuals": f"{EVALUATE_FORECASTS_NAMESPACE}.forecasts_with_actuals",
        "forecast_inputs": f"{FORECAST_DAY_AHEAD_PRICES_NAMESPACE}.evaluation_features",
        "shared_features": "backtest.day_ahead_features",
        "selected": "backtest.selected_prices",
        "lags": "backtest.price_lag_matches",
        "labels": f"{TRAIN_MODEL_VERSIONS_NAMESPACE}.training_price_actuals_by_window",
        "examples": f"{TRAIN_MODEL_VERSIONS_NAMESPACE}.training_examples_by_window",
    }, "forecast_trace")])


def read_forecast_trace(output: Path, snapshot: Path, delivery_utc: datetime) -> ForecastTrace:
    """Inspect persisted artifacts using the same node and catalog as the CLI."""
    catalog = forecast_catalog({"backtest_output": str(output), "snapshot_path": str(snapshot)})
    node, = inspect_delivery_interval().nodes
    values = {name: delivery_utc if name == "params:delivery_utc" else catalog.load(name) for name in node.inputs}
    return node.run(values)["forecast_trace"]
