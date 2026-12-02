"""Build delivery features at issue time and forecast with the selected fit."""
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import cast

from kedro.pipeline import Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.inference.prediction import predict_delivery_day_prices
from forecasts.inference.contracts import VersionedPredictions
from forecasts.inputs.selection import PriceSource
from forecasts.market import issue_deadline, require_quarters
from forecasts.model.features import (
    DeliveryDayFeatureRequest, build_feature_requests, build_day_ahead_features, prepare_delivery_intervals,
)
from forecasts.model.operations import execute, table_node
from forecasts.model.tables import Features
from forecasts.training.fit import PublishedFit
from forecasts.model.window import TrainingWindow, required_training_window


def inference_feature_requests(delivery_date: date, require_complete: bool,
                               issue_time: datetime | None) -> list[DeliveryDayFeatureRequest]:
    """Select the historical or live cutoff for the requested delivery day."""
    end = delivery_date + timedelta(days=1)
    return build_feature_requests(delivery_date, end, complete_from=delivery_date if require_complete else end,
                                  issue_time=issue_time)


def _validate_fit(fit: PublishedFit, window: TrainingWindow, config: RunConfig) -> PublishedFit:
    if fit.window != window:
        raise ValueError(f"Fit {fit.model_version_id} does not match the requested training window")
    requested = replace(config, evaluation_start=fit.config.evaluation_start, end_exclusive=fit.config.end_exclusive)
    if fit.config != requested:
        raise ValueError(f"Fit {fit.model_version_id} does not match the requested configuration")
    return fit


def forecast_delivery_day_prices(rows: DataFrame[Features], fit: PublishedFit, config: RunConfig,
                      delivery_date: date, issue_time: datetime | None) -> DataFrame[VersionedPredictions]:
    """Forecast the complete delivery grid using the fit valid at that cutoff."""
    require_quarters(rows["delivery_utc"], delivery_date, delivery_date + timedelta(days=1), "Requested delivery features")
    expected_cutoff = issue_deadline(delivery_date, issue_time is not None, issue_time)
    if rows["information_cutoff_utc"].unique().to_list() != [expected_cutoff]:
        raise ValueError(f"Forecast features do not match the information cutoff for {delivery_date}")
    _validate_fit(fit, required_training_window(delivery_date, config.train_start), config)
    return predict_delivery_day_prices(rows, fit.models, fit.reference, fit.window.end_exclusive, fit.model_version_id, fit.config)


def create_pipeline() -> Pipeline:
    config, date_param, issue_time = "forecast_run_config", "params:delivery_date", "params:issue_time"
    return Pipeline([
        prepare_delivery_intervals(inference_feature_requests, [date_param, "params:require_complete", issue_time], "inference"),
        build_day_ahead_features("price_history", "inference.delivery_intervals", "inference.day_ahead_features", "inference"),
        table_node(forecast_delivery_day_prices, ["inference.day_ahead_features", "published_model_version", config, date_param, issue_time],
                   "inference.day_ahead_forecasts"),
    ])


def run_inference(prices: PriceSource, fit: PublishedFit, request: DeliveryDayFeatureRequest) -> DataFrame[VersionedPredictions]:
    """Run the registered inference graph on a verified input selection and fit."""
    return cast(DataFrame[VersionedPredictions], execute(
        create_pipeline(), price_history=prices, published_model_version=fit, forecast_run_config=fit.config, **{
            "params:delivery_date": request.delivery_day,
            "params:issue_time": request.information_cutoff_utc if request.live else None,
            "params:require_complete": request.require_complete,
        },
    ))
