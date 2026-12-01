"""Fit the models and reference for every training cutoff in a backtest."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial
from itertools import groupby
import json
from pathlib import Path
import shutil
from typing import cast

from kedro.io import AbstractDataset
from kedro.pipeline import Node, Pipeline
from kedro_datasets.partitions import PartitionedDataset
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import BacktestArtifacts, FitRecord
from forecasts.inputs.prices import PriceVersions
from forecasts.inputs.snapshot import canonical
from forecasts.model.contracts import Reference
from forecasts.model.operations import schema_preview
from forecasts.model.reference import fit_reference
from forecasts.model.tables import Features, TrainingRows
from forecasts.model.training import fit_models, load_models, pair_training_labels, save_models, training_window_labels
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.provenance import digest


@dataclass(frozen=True)
class ScheduledFit:
    """Training cutoff and exclusive end of the delivery days this fit serves."""
    window: TrainingWindow
    forecast_end_exclusive: date


def plan_training_windows(config: RunConfig) -> dict[str, ScheduledFit]:
    """Key fits by effective delivery date, even if scoring starts mid-window."""
    days = (config.evaluation_start + timedelta(days=i)
            for i in range((config.end_exclusive - config.evaluation_start).days))
    return {window.end_exclusive.isoformat(): ScheduledFit(window, max(group) + timedelta(days=1))
            for window, group in groupby(days, key=lambda day: required_training_window(day, config.train_start))}


type LabelPartitions = dict[str, Callable[[], DataFrame[PriceVersions]]]
type TrainingPartitions = dict[str, Callable[[], DataFrame[TrainingRows]]]


def select_fit_labels(prices: DataFrame[PriceVersions], schedule: dict[str, ScheduledFit]) -> LabelPartitions:
    """Select the eligible price revisions separately at each fit cutoff."""
    def labels(window: TrainingWindow) -> DataFrame[PriceVersions]:
        return cast(DataFrame[PriceVersions], training_window_labels(prices, window))

    return {key: partial(labels, fit.window) for key, fit in schedule.items()}


def build_training_examples(labels: LabelPartitions, features: DataFrame[Features],
                            schedule: dict[str, ScheduledFit]) -> TrainingPartitions:
    """Join features to the eligible price revisions in each training window."""
    def examples(key: str) -> DataFrame[TrainingRows]:
        return pair_training_labels(labels[key](), features, schedule[key].window)

    return {key: partial(examples, key) for key in schedule}


@dataclass(frozen=True)
class ModelFiles:
    training_rows: int
    files_sha256: dict[str, str]


def fit_price_models(examples: TrainingPartitions, schedule: dict[str, ScheduledFit],
                     config: RunConfig, artifacts: BacktestArtifacts) -> dict[str, ModelFiles]:
    """Fit or restore each native model and preserve its exact bytes with the run."""
    files = ["failures.json", *(f"{name}.cbm" for name in config.features)]
    result = {}
    for key, fit in schedule.items():
        rows = examples[key]()
        directory = artifacts.output / "models" / key
        if artifacts.restore_models is None:
            save_models(directory, fit_models(rows, config, fit.window))
        else:
            source = artifacts.restore_models / key
            load_models(source, config)
            if source.resolve() != directory.resolve():
                directory.mkdir(parents=True, exist_ok=True)
                for name in files:
                    shutil.copyfile(source / name, directory / name)
        result[key] = ModelFiles(len(rows), {name: digest(directory / name) for name in files})
    return result


def calibrate_references(prices: DataFrame[PriceVersions], examples: TrainingPartitions, labels: LabelPartitions,
                         config: RunConfig) -> dict[str, Reference]:
    """Calibrate each reference using the same paired examples as its price model."""
    return {key: fit_reference(prices, read_examples(), labels[key](), config)
            for key, read_examples in examples.items()}


def publish_scheduled_fits(schedule: dict[str, ScheduledFit], models: dict[str, ModelFiles],
                           references: dict[str, Reference], config: RunConfig,
                           artifacts: BacktestArtifacts) -> list[FitRecord]:
    """Complete each fit bundle and identify the files used for prediction."""
    (artifacts.output / "config.json").write_bytes(canonical(config.to_dict()))
    fits = []
    for key, fit in schedule.items():
        reference_file = artifacts.output / "models" / key / "reference.json"
        reference_file.write_text(json.dumps(references[key], sort_keys=True))
        files = {**models[key].files_sha256, "reference.json": digest(reference_file)}
        fits.append(FitRecord(first_delivery_day=key, end_exclusive=fit.forecast_end_exclusive.isoformat(),
                              fit_cutoff=fit.window.label_cutoff_utc.isoformat(), training_rows=models[key].training_rows,
                              reference=references[key], fit_failures={}, files_sha256=files))
    return fits


def training_pipeline() -> Pipeline:
    prices, config, features, artifacts = ("verified_price_snapshot", "forecast_run_config",
                                          "day_ahead_price_features", "params:fit_storage")
    return Pipeline([
        Node(plan_training_windows, config, "training_windows"),
        Node(select_fit_labels, [prices, "training_windows"], "fit_labels", preview_fn=schema_preview(PriceVersions)),
        Node(build_training_examples, ["fit_labels", features, "training_windows"], "training_rows",
             preview_fn=schema_preview(TrainingRows)),
        Node(fit_price_models, ["training_rows", "training_windows", config, artifacts], "price_models"),
        Node(calibrate_references, [prices, "training_rows", "fit_labels", config], "seasonal_references"),
        Node(publish_scheduled_fits, ["training_windows", "price_models", "seasonal_references", config, artifacts],
             "published_fit_records"),
    ], namespace="train_model", inputs={prices, config, features}, parameters="fit_storage", outputs="published_fit_records")


def training_partitions_catalog(output: Path) -> dict[str, AbstractDataset]:
    """Keep fold tables independently readable under their effective delivery date."""
    return {f"train_model.{name}": PartitionedDataset(
                path=output / name, filename_suffix=".parquet", overwrite=True,
                dataset={"type": "polars.EagerPolarsDataset", "file_format": "parquet", "save_args": {"compression": "zstd"}})
            for name in ("fit_labels", "training_rows")}
