"""Forecast and score historical delivery days with saved model versions."""
from dataclasses import replace

from kedro.pipeline import Node, Pipeline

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
