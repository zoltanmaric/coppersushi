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
from forecasts.model.price_features import (CutoffPriceRevisions, CutoffPriceValues, DeliveryQuarters, PriceFeatures,
                                           RequestedQuarters, assemble_lag_features, match_cutoff_lags, match_lags,
                                           summarize_cutoff_prices)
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
    grid = requested_quarters(requests)
    return cast(DataFrame[Features], execute(period_feature_operation(), delivery_quarters=grid, prices=prices))


def requested_quarters(requests: Sequence[FeatureRequest]) -> DataFrame[RequestedQuarters]:
    if not requests:
        raise ValueError("At least one feature request is required")
    grids = [delivery_quarters(request).with_columns(
        pl.lit(request.delivery_day).alias("delivery_date"),
        pl.lit(request.live).alias("live"),
        pl.lit(request.require_complete).alias("require_complete")) for request in requests]
    return RequestedQuarters.validate(pl.concat(grids))


def select_prices_at_cutoffs(prices: PriceSource, quarters: DataFrame[RequestedQuarters]
                             ) -> DataFrame[CutoffPriceRevisions] | DataFrame[CutoffPriceValues]:
    """Select prices separately for each delivery day and keep the cutoff that admitted them."""
    frames = []
    for day in quarters.partition_by("delivery_date", maintain_order=True):
        grid = cast(DataFrame[DeliveryQuarters], day.select("delivery_utc", "information_cutoff_utc"))
        selected = select_observations(prices, grid, day["require_complete"].unique().item(),
                                       live=day["live"].unique().item())
        frames.append(selected.with_columns(
            pl.lit(day["delivery_date"].item(0)).alias("delivery_date"),
            pl.lit(day["information_cutoff_utc"].item(0)).alias("information_cutoff_utc")))
    selected_prices = pl.concat(frames)
    if "version_id" in selected_prices.columns:
        return CutoffPriceRevisions.validate(selected_prices)
    return CutoffPriceValues.validate(selected_prices)


def assemble_period_features(prices: DataFrame[PriceFeatures], calendar: DataFrame[CalendarFeatures],
                             quarters: DataFrame[RequestedQuarters]) -> DataFrame[Features]:
    """Join on physical delivery quarters and enforce each requested day's coverage."""
    rows = assemble_price_calendar(prices, calendar)
    required = quarters.filter(pl.col("require_complete")).select("delivery_utc")
    for checked in rows.join(required, on="delivery_utc", how="semi").partition_by("delivery_date"):
        day = checked["delivery_date"].item(0)
        require_static_features(cast(DataFrame[Features], checked), day, day + timedelta(days=1))
    return rows


@cache
def period_feature_operation() -> Pipeline:
    return Pipeline([
        table_node(select_prices_at_cutoffs, ["prices", "delivery_quarters"], "selected_price_revisions"),
        table_node(match_cutoff_lags, ["selected_price_revisions", "delivery_quarters"], "lag_revisions"),
        table_node(summarize_cutoff_prices, ["selected_price_revisions", "delivery_quarters", "lag_revisions"],
                   "as_of_price_features"),
        table_node(build_calendar_features, "delivery_quarters", "calendar_features"),
        table_node(assemble_period_features, ["as_of_price_features", "calendar_features", "delivery_quarters"],
                   "day_ahead_price_features"),
    ])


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
def price_lag_operation() -> Pipeline:
    return Pipeline([
        table_node(match_lags, ["selected_price_revisions", "delivery_quarters"], "lag_revisions"),
        table_node(assemble_lag_features, ["selected_price_revisions", "delivery_quarters", "lag_revisions"], "price_features"),
    ], namespace="price_lags", inputs={"selected_price_revisions", "delivery_quarters"}, outputs="price_features")


@cache
def day_feature_operation() -> Pipeline:
    return Pipeline([
        price_lag_operation(),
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
