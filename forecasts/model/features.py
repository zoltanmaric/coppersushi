"""Build model inputs from eligible prices and the Berlin delivery calendar."""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache
from typing import cast

from kedro.pipeline import Node, Pipeline
import numpy as np
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.inputs.prices import PriceHistory, PriceVersions
from forecasts.inputs.selection import PriceSource, eligible_prices
from forecasts.market import cutoff, issue_deadline, quarters, require_quarters
from forecasts.model.calendar import assemble_price_calendar, build_calendar_features
from forecasts.model.contracts import FloatArray
from forecasts.model.coverage import require_static_features
from forecasts.config import LAGS
from forecasts.model.operations import execute, table_node
from forecasts.model.price_features import assemble_lag_features, match_lags
from forecasts.model.tables import Features, TrainingRows


@dataclass(frozen=True)
class FeatureRequest:
    delivery_day: date
    information_cutoff_utc: datetime
    live: bool
    require_complete: bool


def live_feature_request(day: date, issue_time: datetime, require_complete: bool) -> FeatureRequest:
    return FeatureRequest(day, issue_deadline(day, True, issue_time), True, require_complete)


def historical_feature_request(day: date, require_complete: bool) -> FeatureRequest:
    return FeatureRequest(day, cutoff(day), False, require_complete)


def historical_feature_requests(start: date, end: date, *, complete_from: date) -> tuple[FeatureRequest, ...]:
    if start >= end:
        raise ValueError("Feature start must precede end")
    days = (start + timedelta(days=offset) for offset in range((end - start).days))
    return tuple(historical_feature_request(day, day >= complete_from) for day in days)


def build_day_ahead_price_features(prices: PriceSource, requests: Sequence[FeatureRequest]) -> DataFrame[Features]:
    """Materialize point-in-time rows for the requested delivery days, once per physical quarter."""
    if not requests:
        raise ValueError("At least one feature request is required")
    frames = [cast(DataFrame[Features], execute(day_feature_operation(), prices=prices, request=request))
              for request in requests]
    return Features.validate(pl.concat(frames))


def select_delivery_features(rows: DataFrame[Features], request: FeatureRequest) -> DataFrame[Features]:
    selected = rows.filter((pl.col("delivery_date") == request.delivery_day) & (pl.col("information_cutoff_utc") == request.information_cutoff_utc))
    require_quarters(selected["delivery_utc"], request.delivery_day, request.delivery_day + timedelta(days=1), "Requested delivery features")
    return cast(DataFrame[Features], selected)


def feature_matrix(rows: DataFrame[Features] | DataFrame[TrainingRows], fields: Sequence[str]) -> FloatArray:
    """Select the frozen feature columns, mapping missing values to NaN."""
    return rows.select(fields).to_numpy().astype(np.float64, copy=False)


def delivery_quarters(request: FeatureRequest) -> list[datetime]:
    """Physical UTC intervals belonging to the local delivery day."""
    return list(quarters(request.delivery_day, request.delivery_day + timedelta(days=1)))


def select_observations(prices: PriceSource, request: FeatureRequest) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    """Keep the original revision evidence supplied by the snapshot reader."""
    earliest = request.delivery_day - timedelta(days=max(LAGS))
    observations = eligible_prices(prices, request.delivery_day, request.information_cutoff_utc, live=request.live, earliest_day=earliest)
    if request.require_complete:
        require_lag_coverage(observations, request.delivery_day, request.information_cutoff_utc)
    return observations


def validate_day_features(rows: DataFrame[Features], request: FeatureRequest) -> DataFrame[Features]:
    if request.live:
        rows = Features.validate(rows.with_columns(pl.lit(request.information_cutoff_utc).alias("information_cutoff_utc")))
    if request.require_complete:
        require_static_features(rows, request.delivery_day, request.delivery_day + timedelta(days=1))
    return rows


@cache
def day_feature_operation() -> Pipeline:
    price_lags = Pipeline([
        table_node(select_observations, ["prices", "request"], "selected_price_revisions"),
        table_node(match_lags, ["selected_price_revisions", "delivery_quarters"], "lag_revisions"),
        table_node(assemble_lag_features, ["selected_price_revisions", "delivery_quarters", "lag_revisions"], "price_features"),
    ], namespace="price_lags", inputs={"prices", "request", "delivery_quarters"}, outputs="price_features")
    calendar = Pipeline([
        table_node(build_calendar_features, "delivery_quarters", "calendar_features"),
    ], namespace="calendar", inputs="delivery_quarters", outputs="calendar_features")
    return Pipeline([
        Node(delivery_quarters, "request", "delivery_quarters"),
        price_lags, calendar,
        table_node(assemble_price_calendar, ["price_features", "calendar_features"], "joined_features"),
        table_node(validate_day_features, ["joined_features", "request"], "delivery_day_features"),
    ])


def require_lag_coverage(history: DataFrame[PriceHistory] | DataFrame[PriceVersions],
                         day: date, deadline: datetime) -> None:
    observed = {timestamp for timestamp, value in history.select("valid_utc", "price_eur_mwh").iter_rows() if value is not None}
    for lag in LAGS:
        lag_day = day - timedelta(days=lag)
        stop = lag_day + timedelta(days=1)
        require_quarters((timestamp for timestamp in quarters(lag_day, stop) if timestamp in observed),
                         lag_day, stop,
                         f"Eligible prices at {deadline.isoformat()} for delivery {day} (D-{lag})")
