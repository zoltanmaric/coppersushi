"""Fit each scheduled window using the point-in-time price actuals and examples it owns."""
from collections.abc import Callable
from datetime import date
from functools import partial
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import FitBatch, FitBundle, LoadedFit, ModelFit, ScheduledFit, plan_training_schedule
from forecasts.inputs.prices import PriceVersions
from forecasts.model.contracts import Reference
from forecasts.model.operations import schema_preview
from forecasts.model.reference import calibrate_seasonal_reference
from forecasts.model.tables import Features, TrainingRows
from forecasts.model.training import train_price_models, build_training_examples, select_price_actuals_at_cutoff
from forecasts.model.window import TrainingWindow


type TrainingPriceActualsByWindow = dict[str, Callable[[], DataFrame[PriceVersions]]]
type TrainingExamplesByWindow = dict[str, Callable[[], DataFrame[TrainingRows]]]


def select_training_price_actuals_by_window(prices: DataFrame[PriceVersions], schedule: dict[date, ScheduledFit]) -> TrainingPriceActualsByWindow:
    """Select the eligible price revisions separately at each fit cutoff."""
    def select_actuals(window: TrainingWindow) -> DataFrame[PriceVersions]:
        return cast(DataFrame[PriceVersions], select_price_actuals_at_cutoff(prices, window))

    return {key.isoformat(): partial(select_actuals, fit.window) for key, fit in schedule.items()}


def build_training_examples_by_window(actuals: TrainingPriceActualsByWindow, features: DataFrame[Features],
                                      schedule: dict[date, ScheduledFit]) -> TrainingExamplesByWindow:
    """Join features to the eligible price revisions in each training window."""
    def examples(key: date) -> DataFrame[TrainingRows]:
        return build_training_examples(actuals[key.isoformat()](), features, schedule[key].window)

    return {key.isoformat(): partial(examples, key) for key in schedule}


def train_price_models_by_window(examples: TrainingExamplesByWindow, schedule: dict[date, ScheduledFit],
                                 config: RunConfig, restore: FitBundle | None) -> dict[date, ModelFit | LoadedFit]:
    """Fit the native models, or use a verified fit for the same configuration and training cutoff."""
    if restore is not None:
        restore.require_config(config, allow_evaluation_slice=True)
    result: dict[date, ModelFit | LoadedFit] = {}
    for day, fit in schedule.items():
        rows = examples[day.isoformat()]()
        if restore is None:
            result[day] = ModelFit(dict(train_price_models(rows, config, fit.window)), len(rows))
        else:
            saved = restore.fits[day]
            if saved.record.training_rows != len(rows):
                raise ValueError(f"Fit {day} training row count differs from restored fit")
            result[day] = saved
    return result


def calibrate_seasonal_references_by_window(prices: DataFrame[PriceVersions], examples: TrainingExamplesByWindow, actuals: TrainingPriceActualsByWindow,
                                            config: RunConfig, restore: FitBundle | None) -> dict[date, Reference]:
    """Preserve the published calibration on restore, or fit it from the paired training examples."""
    if restore is not None:
        restore.require_config(config, allow_evaluation_slice=True)
        return {day: restore.fits[day].reference for day in plan_training_schedule(config)}
    return {date.fromisoformat(key): calibrate_seasonal_reference(prices, read_examples(), actuals[key](), config)
            for key, read_examples in examples.items()}


def assemble_model_version_batch(schedule: dict[date, ScheduledFit], models: dict[date, ModelFit | LoadedFit],
                                 references: dict[date, Reference], config: RunConfig) -> FitBatch:
    return FitBatch(config, schedule, models, references)


def prepare_scheduled_model_versions() -> Pipeline:
    prices, config, features = "verified_price_snapshot", "forecast_run_config", "backtest.day_ahead_features"
    schedule = "training_schedule"
    actuals = "training_price_actuals_by_window"
    examples = "training_examples_by_window"
    restore = "model_versions_to_restore"
    return Pipeline([
        Node(plan_training_schedule, config, schedule),
        Node(select_training_price_actuals_by_window, [prices, schedule], actuals,
             preview_fn=schema_preview(PriceVersions)),
        Node(build_training_examples_by_window, [actuals, features, schedule], examples,
             preview_fn=schema_preview(TrainingRows)),
        Node(train_price_models_by_window, [examples, schedule, config, restore], "price_models"),
        Node(calibrate_seasonal_references_by_window, [prices, examples, actuals, config, restore], "seasonal_references"),
        Node(assemble_model_version_batch, [schedule, "price_models", "seasonal_references", config],
             "published_model_versions"),
    ], namespace="prepare_scheduled_model_versions", inputs={prices, config, features, restore},
       outputs="published_model_versions")
