"""Build delivery features at issue time and forecast with the selected fit."""
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import cast

from kedro.pipeline import Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import forecast_day_ahead_prices
from forecasts.evaluation.contracts import Predictions
from forecasts.inputs.selection import PriceSource
from forecasts.market import issue_deadline, require_quarters
from forecasts.model.features import (
    FeatureRequest, historical_feature_request, live_feature_request, period_feature_operation, requested_quarters,
)
from forecasts.model.operations import execute, table_node
from forecasts.model.price_features import RequestedQuarters
from forecasts.model.tables import Features
from forecasts.model.training import PublishedFit
from forecasts.model.window import TrainingWindow, required_training_window


def build_delivery_quarters(delivery_date: date, require_complete: bool,
                            issue_time: datetime | None) -> DataFrame[RequestedQuarters]:
    """Build the delivery grid using either the historical or the live cutoff."""
    request = (historical_feature_request(delivery_date, require_complete) if issue_time is None
               else live_feature_request(delivery_date, issue_time, require_complete))
    return requested_quarters([request])


def _validate_fit(fit: PublishedFit, window: TrainingWindow, config: RunConfig) -> PublishedFit:
    if fit.window != window:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested training window")
    requested = replace(config, evaluation_start=fit.config.evaluation_start, end_exclusive=fit.config.end_exclusive)
    if fit.config != requested:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested configuration")
    return fit


def forecast_with_fit(rows: DataFrame[Features], fit: PublishedFit, config: RunConfig,
                      delivery_date: date, issue_time: datetime | None) -> DataFrame[Predictions]:
    """Forecast the complete delivery grid using the fit valid at that cutoff."""
    require_quarters(rows["delivery_utc"], delivery_date, delivery_date + timedelta(days=1), "Requested delivery features")
    expected_cutoff = issue_deadline(delivery_date, issue_time is not None, issue_time)
    if rows["information_cutoff_utc"].unique().to_list() != [expected_cutoff]:
        raise ValueError(f"Forecast features do not match the information cutoff for {delivery_date}")
    _validate_fit(fit, required_training_window(delivery_date, config.train_start), config)
    return forecast_day_ahead_prices(rows, fit.models, fit.reference, fit.window.end_exclusive, fit.fit_id, fit.config)


def create_pipeline() -> Pipeline:
    config, date_param, issue_time = "forecast_run_config", "params:delivery_date", "params:issue_time"
    delivery_features = Pipeline([
        table_node(build_delivery_quarters, [date_param, "params:require_complete", issue_time], "delivery_quarters"),
        period_feature_operation(),
    ], namespace="build_day_ahead_price_features", inputs={"prices": "price_history"},
       parameters={"delivery_date", "require_complete", "issue_time"}, outputs={
           "day_ahead_price_features": "requested_price_features",
       })
    forecast = table_node(forecast_with_fit, ["requested_price_features", "published_fit", config, date_param, issue_time],
                          "final_forecast")
    return delivery_features + Pipeline([forecast])


def run_inference(prices: PriceSource, fit: PublishedFit, request: FeatureRequest) -> DataFrame[Predictions]:
    """Run the registered inference graph on a verified input selection and fit."""
    return cast(DataFrame[Predictions], execute(
        create_pipeline(), price_history=prices, published_fit=fit, forecast_run_config=fit.config, **{
            "params:delivery_date": request.delivery_day,
            "params:issue_time": request.information_cutoff_utc if request.live else None,
            "params:require_complete": request.require_complete,
        },
    ))
