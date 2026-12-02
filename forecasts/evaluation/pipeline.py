"""Forecast and score historical delivery days with saved model versions."""
from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from kedro.io import MemoryDataset
from kedro.pipeline import Node, Pipeline
from kedro_datasets._typing import JSONPreview
import polars as pl

from forecasts.config import RunConfig
from forecasts.date_range import DateRange
from forecasts.model.window import serving_periods
from forecasts.training.fit_records import FitBundle
from forecasts.evaluation.forecast_pipeline import forecast_day_ahead_prices
from forecasts.evaluation.score_pipeline import evaluate_forecasts


EVALUATE_MODEL_VERSIONS_NAMESPACE = "evaluate_model_versions"


def evaluate_model_versions() -> Pipeline:
    return Pipeline([
        Node(select_scheduled_model_versions, ["published_model_versions", "forecast_run_config"], "scheduled_model_versions"),
        forecast_day_ahead_prices(),
        evaluate_forecasts(),
    ], namespace=EVALUATE_MODEL_VERSIONS_NAMESPACE, prefix_datasets_with_namespace=False)


def create_pipeline() -> Pipeline:
    return Pipeline(evaluate_model_versions(), inputs={
        "published_model_versions": "stored_model_versions",
        "backtest.day_ahead_features": "stored_day_ahead_features",
    })


def select_scheduled_model_versions(bundle: FitBundle, config: RunConfig) -> FitBundle:
    """Select the verified versions serving the requested dates and retain their training configuration."""
    training_config = replace(bundle.config, evaluation_start=config.evaluation_start, end_exclusive=config.end_exclusive)
    if training_config != config:
        raise ValueError("Published fit training configuration or snapshot differs from the requested run")
    deliveries = DateRange(start=config.evaluation_start, end_exclusive=config.end_exclusive)
    windows = {window.end_exclusive: period for window, period in serving_periods(deliveries, config.train_start)}
    if missing := windows.keys() - bundle.fits.keys():
        raise ValueError(f"No preserved scheduled fit for {sorted(missing)}")
    if config.evaluation_start < bundle.config.evaluation_start or config.end_exclusive > bundle.config.end_exclusive:
        raise ValueError(f"Requested deliveries [{config.evaluation_start}, {config.end_exclusive}) exceed "
                         f"the published model coverage [{bundle.config.evaluation_start}, {bundle.config.end_exclusive})")
    selected = {}
    for day, requested in windows.items():
        fit = bundle.fits[day]
        available = fit.forecast_period
        if fit.record.first_delivery_day != day or not available.start <= requested.start < requested.end_exclusive <= available.end_exclusive:
            raise ValueError(f"Published model for {day} does not cover [{requested.start}, {requested.end_exclusive})")
        selected[day] = replace(fit, forecast_period=requested)
    return FitBundle(bundle.config, selected)


class ScheduledModelVersionsDataset(MemoryDataset):
    """Pass the selected versions to forecasting and scoring and retain their serving dates for Viz."""

    def __init__(self, filepath: str | Path) -> None:
        super().__init__(copy_mode="assign")
        self.filepath = Path(filepath)

    def save(self, data: FitBundle) -> None:
        selection = {day.isoformat(): {"model_version_id": fit.record.model_version_id,
                                       "forecast_start": fit.forecast_period.start.isoformat(),
                                       "forecast_end_exclusive": fit.forecast_period.end_exclusive.isoformat(),
                                       "files_sha256": fit.record.files_sha256}
                     for day, fit in data.fits.items()}
        with TemporaryDirectory(dir=self.filepath.parent) as temp:
            staged = Path(temp) / self.filepath.name
            staged.write_text(json.dumps(selection, indent=2))
            staged.replace(self.filepath)
        super().save(data)

    def preview(self) -> JSONPreview:
        if self.filepath.exists():
            return JSONPreview(self.filepath.read_text())
        # Earlier evaluations retain the issued version on every delivery interval.
        forecasts = pl.scan_parquet(self.filepath.with_name("evaluation_predictions.parquet"))
        periods = (forecasts.group_by("fold", "model_version_id")
                   .agg(pl.col("delivery_date").min().alias("start"), pl.col("delivery_date").max().alias("last"))
                   .sort("fold").collect())
        selection = {day.isoformat(): {"model_version_id": version, "forecast_start": start.isoformat(),
                                       "forecast_end_exclusive": (last + timedelta(days=1)).isoformat()}
                     for day, version, start, last in periods.iter_rows()}
        if len(selection) != periods.height:
            raise ValueError("Saved forecasts name multiple versions for the same scheduled fit")
        return JSONPreview(json.dumps(selection))
