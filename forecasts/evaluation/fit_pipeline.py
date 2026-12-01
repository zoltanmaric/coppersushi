"""Fit each scheduled window using the point-in-time labels and examples it owns."""
from collections.abc import Callable
from datetime import date
from functools import partial
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import FitBatch, FitBundle, LoadedFit, ModelFit, ScheduledFit, plan_training_windows
from forecasts.inputs.prices import PriceVersions
from forecasts.model.contracts import Reference
from forecasts.model.operations import schema_preview
from forecasts.model.reference import fit_reference
from forecasts.model.tables import Features, TrainingRows
from forecasts.model.training import fit_models, pair_training_labels, training_window_labels
from forecasts.model.window import TrainingWindow


type LabelPartitions = dict[str, Callable[[], DataFrame[PriceVersions]]]
type TrainingPartitions = dict[str, Callable[[], DataFrame[TrainingRows]]]


def select_fit_labels(prices: DataFrame[PriceVersions], schedule: dict[date, ScheduledFit]) -> LabelPartitions:
    """Select the eligible price revisions separately at each fit cutoff."""
    def labels(window: TrainingWindow) -> DataFrame[PriceVersions]:
        return cast(DataFrame[PriceVersions], training_window_labels(prices, window))

    return {key.isoformat(): partial(labels, fit.window) for key, fit in schedule.items()}


def build_training_examples(labels: LabelPartitions, features: DataFrame[Features],
                            schedule: dict[date, ScheduledFit]) -> TrainingPartitions:
    """Join features to the eligible price revisions in each training window."""
    def examples(key: date) -> DataFrame[TrainingRows]:
        return pair_training_labels(labels[key.isoformat()](), features, schedule[key].window)

    return {key.isoformat(): partial(examples, key) for key in schedule}


def fit_price_models(examples: TrainingPartitions, schedule: dict[date, ScheduledFit],
                     config: RunConfig, restore: FitBundle | None) -> dict[date, ModelFit | LoadedFit]:
    """Fit the native models, or use a verified fit for the same configuration and training cutoff."""
    if restore is not None:
        restore.require_config(config, allow_evaluation_slice=True)
    result: dict[date, ModelFit | LoadedFit] = {}
    for day, fit in schedule.items():
        rows = examples[day.isoformat()]()
        if restore is None:
            result[day] = ModelFit(dict(fit_models(rows, config, fit.window)), len(rows))
        else:
            saved = restore.fits[day]
            if saved.record.training_rows != len(rows):
                raise ValueError(f"Fit {day} training row count differs from restored fit")
            result[day] = saved
    return result


def calibrate_references(prices: DataFrame[PriceVersions], examples: TrainingPartitions, labels: LabelPartitions,
                         config: RunConfig, restore: FitBundle | None) -> dict[date, Reference]:
    """Preserve the published calibration on restore, or fit it from the paired training examples."""
    if restore is not None:
        restore.require_config(config, allow_evaluation_slice=True)
        return {day: restore.fits[day].reference for day in plan_training_windows(config)}
    return {date.fromisoformat(key): fit_reference(prices, read_examples(), labels[key](), config)
            for key, read_examples in examples.items()}


def assemble_fit_bundle(schedule: dict[date, ScheduledFit], models: dict[date, ModelFit | LoadedFit],
                        references: dict[date, Reference], config: RunConfig) -> FitBatch:
    return FitBatch(config, schedule, models, references)


def training_pipeline() -> Pipeline:
    prices, config, features = "verified_price_snapshot", "forecast_run_config", "day_ahead_price_features"
    return Pipeline([
        Node(plan_training_windows, config, "training_windows"),
        Node(select_fit_labels, [prices, "training_windows"], "fit_labels", preview_fn=schema_preview(PriceVersions)),
        Node(build_training_examples, ["fit_labels", features, "training_windows"], "training_rows",
             preview_fn=schema_preview(TrainingRows)),
        Node(fit_price_models, ["training_rows", "training_windows", config, "restore_fit_source"], "price_models"),
        Node(calibrate_references, [prices, "training_rows", "fit_labels", config, "restore_fit_source"], "seasonal_references"),
        Node(assemble_fit_bundle, ["training_windows", "price_models", "seasonal_references", config], "published_fits"),
    ], namespace="train_model", inputs={prices, config, features, "restore_fit_source"}, outputs="published_fits")
