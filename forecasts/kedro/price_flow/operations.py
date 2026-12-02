"""Stages for the archive replay project's single-day graphs."""
from datetime import timedelta
from functools import cache
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.inputs.prices import PriceHistory, PriceVersions
from forecasts.market import require_quarters
from forecasts.model.calendar import assemble_price_calendar, build_calendar_features
from forecasts.model.coverage import require_static_features
from forecasts.model.features import DeliveryDayFeatureRequest
from forecasts.model.operations import table_node
from forecasts.model.price_features import PriceFeatures, assemble_lag_features, match_lags
from forecasts.model.reference import calibrate_seasonal_reference
from forecasts.model.tables import CalendarFeatures, Features, TrainingRows
from forecasts.model.window import TrainingWindow
from forecasts.training.fit import (assemble_model_version, build_training_examples,
                                    select_price_actuals_at_cutoff, train_price_models)


def pair_training_labels(fit_labels: DataFrame[PriceVersions] | DataFrame[PriceHistory], features: DataFrame[Features],
                        window: TrainingWindow) -> DataFrame[TrainingRows]:
    return build_training_examples(fit_labels, features, window)


@cache
def model_training() -> Pipeline:
    return Pipeline([
        table_node(select_price_actuals_at_cutoff, ["prices", "training_window"], "fit_labels"),
        table_node(pair_training_labels, ["fit_labels", "day_ahead_price_features", "training_window"], "training_rows"),
        Node(train_price_models, ["training_rows", "forecast_run_config", "training_window"], "fitted_models"),
        Node(calibrate_seasonal_reference, ["prices", "training_rows", "fit_labels", "forecast_run_config"], "seasonal_reference"),
        Node(assemble_model_version, ["fitted_models", "seasonal_reference", "training_window", "forecast_run_config", "training_rows"], "published_fit"),
    ])


def select_delivery_features(rows: DataFrame[Features], request: DeliveryDayFeatureRequest) -> DataFrame[Features]:
    selected = rows.filter((pl.col("delivery_date") == request.delivery_day) & (pl.col("information_cutoff_utc") == request.information_cutoff_utc))
    require_quarters(selected["delivery_utc"], request.delivery_day, request.delivery_day + timedelta(days=1), "Requested delivery features")
    return cast(DataFrame[Features], selected)


def assemble_delivery_features(prices: DataFrame[PriceFeatures], calendar: DataFrame[CalendarFeatures],
                               require_complete: bool) -> DataFrame[Features]:
    rows = assemble_price_calendar(prices, calendar)
    if require_complete:
        day = rows["delivery_date"].unique().item()
        require_static_features(rows, day, day + timedelta(days=1))
    return rows


@cache
def day_feature_operation() -> Pipeline:
    price_lags = Pipeline([
        table_node(match_lags, ["selected_price_revisions", "delivery_quarters"], "lag_revisions"),
        table_node(assemble_lag_features, ["selected_price_revisions", "delivery_quarters", "lag_revisions"], "price_features"),
    ], namespace="price_lags", inputs={"selected_price_revisions", "delivery_quarters"}, outputs="price_features")
    return Pipeline([
        price_lags,
        table_node(build_calendar_features, "delivery_quarters", "calendar_features"),
        table_node(assemble_delivery_features, ["price_features", "calendar_features", "params:require_complete"],
                   "delivery_day_features"),
    ])
