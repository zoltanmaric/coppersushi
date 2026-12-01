"""Build model inputs from eligible prices and the Berlin delivery calendar."""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import cast

from kedro.pipeline import Pipeline
import numpy as np
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.inputs.prices import PriceHistory, PriceVersions
from forecasts.inputs.selection import PriceSource, eligible_prices
from forecasts.market import BERLIN, cutoff, issue_deadline, quarters, require_quarters
from forecasts.model.calendar import assemble_price_calendar, build_calendar_features
from forecasts.model.contracts import FloatArray
from forecasts.model.coverage import require_static_features
from forecasts.config import LAGS
from forecasts.model.operations import execute, table_node
from forecasts.model.price_features import DeliveryQuarters, PriceFeatures, assemble_lag_features, match_lags
from forecasts.model.tables import CalendarFeatures, Features, TrainingRows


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
    frames = []
    for request in requests:
        grid = delivery_quarters(request)
        observations = select_observations(prices, grid, request.require_complete, live=request.live)
        frame = execute(day_feature_operation(), delivery_quarters=grid, selected_price_revisions=observations,
                        **{"params:require_complete": request.require_complete})
        frames.append(cast(DataFrame[Features], frame))
    return Features.validate(pl.concat(frames))


def select_delivery_features(rows: DataFrame[Features], request: FeatureRequest) -> DataFrame[Features]:
    selected = rows.filter((pl.col("delivery_date") == request.delivery_day) & (pl.col("information_cutoff_utc") == request.information_cutoff_utc))
    require_quarters(selected["delivery_utc"], request.delivery_day, request.delivery_day + timedelta(days=1), "Requested delivery features")
    return cast(DataFrame[Features], selected)


def feature_matrix(rows: DataFrame[Features] | DataFrame[TrainingRows], fields: Sequence[str]) -> FloatArray:
    """Select the frozen feature columns, mapping missing values to NaN."""
    return rows.select(fields).to_numpy().astype(np.float64, copy=False)


def delivery_quarters(request: FeatureRequest) -> DataFrame[DeliveryQuarters]:
    """Physical UTC intervals belonging to the local delivery day."""
    timestamps = list(quarters(request.delivery_day, request.delivery_day + timedelta(days=1)))
    return DeliveryQuarters.validate(pl.DataFrame({"delivery_utc": timestamps}).with_columns(
        pl.lit(request.information_cutoff_utc.astimezone(UTC)).alias("information_cutoff_utc")))


def select_observations(prices: PriceSource, grid: DataFrame[DeliveryQuarters], require_complete: bool,
                        *, live: bool = False) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    """Select eligible revisions using the delivery grid's information cutoff."""
    day = grid["delivery_utc"].item(0).astimezone(BERLIN).date()
    deadline = grid["information_cutoff_utc"].unique().item()
    observations = eligible_prices(prices, day, deadline, live=live, earliest_day=day - timedelta(days=max(LAGS)))
    if require_complete:
        require_lag_coverage(observations, day, deadline)
    return observations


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


def require_lag_coverage(history: DataFrame[PriceHistory] | DataFrame[PriceVersions],
                         day: date, deadline: datetime) -> None:
    observed = {timestamp for timestamp, value in history.select("valid_utc", "price_eur_mwh").iter_rows() if value is not None}
    for lag in LAGS:
        lag_day = day - timedelta(days=lag)
        stop = lag_day + timedelta(days=1)
        require_quarters((timestamp for timestamp in quarters(lag_day, stop) if timestamp in observed),
                         lag_day, stop,
                         f"Eligible prices at {deadline.isoformat()} for delivery {day} (D-{lag})")
