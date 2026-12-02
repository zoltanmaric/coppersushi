"""Fit each scheduled window using the point-in-time price actuals and examples it owns."""
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.backtest.fit_dataset import FitBatch, FitBundleDataset, ModelFit
from forecasts.backtest.windows import BacktestWindow, build_backtest_windows
from forecasts.training.fit_records import FitBundle, TRAIN_MODEL_VERSIONS_NAMESPACE, TrainingExamplesByWindow, TrainingPriceActualsByWindow
from forecasts.inputs.prices import PriceVersions, price_revisions_sha256
from forecasts.model.contracts import Reference
from forecasts.model.feature_evidence import read_feature_artifact
from forecasts.model.operations import schema_preview
from forecasts.model.reference import calibrate_seasonal_reference
from forecasts.model.tables import Features, TrainingRows
from forecasts.training.fit import train_price_models, build_training_examples, select_price_actuals_at_cutoff
from forecasts.model.window import TrainingWindow


def select_training_price_actuals_by_window(prices: DataFrame[PriceVersions], windows: dict[TrainingWindow, BacktestWindow]) -> TrainingPriceActualsByWindow:
    """Select the eligible price revisions separately at each fit cutoff."""
    def select_actuals(window: TrainingWindow) -> DataFrame[PriceVersions]:
        return cast(DataFrame[PriceVersions], select_price_actuals_at_cutoff(prices, window))

    return {window.end_exclusive.isoformat(): partial(select_actuals, window) for window in windows}


def build_training_examples_by_window(actuals: TrainingPriceActualsByWindow, features: DataFrame[Features],
                                      windows: dict[TrainingWindow, BacktestWindow]) -> TrainingExamplesByWindow:
    """Join features to the eligible price revisions in each training window."""
    def examples(window: TrainingWindow) -> DataFrame[TrainingRows]:
        return build_training_examples(actuals[window.end_exclusive.isoformat()](), features, window)

    return {window.end_exclusive.isoformat(): partial(examples, window) for window in windows}


def train_price_models_by_window(examples: TrainingExamplesByWindow, windows: dict[TrainingWindow, BacktestWindow],
                                 config: RunConfig) -> dict[TrainingWindow, ModelFit]:
    """Train the price models on each scheduled window's examples."""
    result = {}
    for window in windows:
        rows = examples[window.end_exclusive.isoformat()]()
        result[window] = ModelFit(dict(train_price_models(rows, config, window)), len(rows))
    return result


def calibrate_seasonal_references_by_window(prices: DataFrame[PriceVersions], examples: TrainingExamplesByWindow, actuals: TrainingPriceActualsByWindow,
                                            windows: dict[TrainingWindow, BacktestWindow], config: RunConfig) -> dict[TrainingWindow, Reference]:
    """Calibrate each window's seasonal reference from its training examples and price actuals."""
    references = {}
    for window in windows:
        partition = window.end_exclusive.isoformat()
        references[window] = calibrate_seasonal_reference(prices, examples[partition](), actuals[partition](), config)
    return references


def publish_model_versions(windows: dict[TrainingWindow, BacktestWindow], models: dict[TrainingWindow, ModelFit],
                           references: dict[TrainingWindow, Reference], config: RunConfig, output: Path,
                           prices: DataFrame[PriceVersions]) -> FitBundle:
    """Return the exact published artifacts for this training run."""
    path = output / "features.parquet"
    payload = path.read_bytes()
    read_feature_artifact(payload, prices, config, path)
    batch = FitBatch(config, windows, models, references, price_revisions_sha256(prices), sha256(payload).hexdigest())
    return FitBundleDataset(output).publish(batch)


def train_model_versions() -> Pipeline:
    prices, config, features = "verified_price_snapshot", "forecast_run_config", "backtest.day_ahead_features"
    windows = "backtest_windows"
    actuals = "training_price_actuals_by_window"
    examples = "training_examples_by_window"
    return Pipeline([
        Node(build_backtest_windows, config, windows),
        Node(select_training_price_actuals_by_window, [prices, windows], actuals,
             preview_fn=schema_preview(PriceVersions)),
        Node(build_training_examples_by_window, [actuals, features, windows], examples,
             preview_fn=schema_preview(TrainingRows)),
        Node(train_price_models_by_window, [examples, windows, config], "price_models"),
        Node(calibrate_seasonal_references_by_window, [prices, examples, actuals, windows, config], "seasonal_references"),
        Node(publish_model_versions, [windows, "price_models", "seasonal_references", config, "params:backtest_output", prices],
             "published_model_versions"),
    ], namespace=TRAIN_MODEL_VERSIONS_NAMESPACE, inputs={prices, config, features}, parameters="backtest_output",
       outputs="published_model_versions")
