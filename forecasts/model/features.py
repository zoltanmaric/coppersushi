"""Build model inputs from eligible prices and the Berlin delivery calendar."""
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import cast

from kedro.pipeline import Node, Pipeline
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
                                           RequestedDeliveryIntervals, match_price_lags,
                                           compute_price_lags_and_summaries)
from forecasts.model.tables import CalendarFeatures, Features, TrainingRows


PREPARE_DELIVERY_INTERVALS_NAMESPACE = "prepare_delivery_intervals"
BUILD_DAY_AHEAD_FEATURES_NAMESPACE = "build_day_ahead_features"


@dataclass(frozen=True)
class DeliveryDayFeatureRequest:
    """Input cutoff and coverage requirements for one delivery day’s quarter-hour features."""

    delivery_day: date
    information_cutoff_utc: datetime
    live: bool
    require_complete: bool


def live_feature_request(day: date, issue_time: datetime, require_complete: bool) -> DeliveryDayFeatureRequest:
    return DeliveryDayFeatureRequest(day, issue_deadline(day, True, issue_time), True, require_complete)


def historical_feature_request(day: date, require_complete: bool) -> DeliveryDayFeatureRequest:
    return DeliveryDayFeatureRequest(day, cutoff(day), False, require_complete)


def build_feature_requests(start: date, end: date, *, complete_from: date,
                           issue_time: datetime | None = None) -> list[DeliveryDayFeatureRequest]:
    if start >= end:
        raise ValueError("Feature start must precede end")
    if issue_time is not None:
        if end - start != timedelta(days=1):
            raise ValueError("A live issue time requires exactly one delivery day")
        return [live_feature_request(start, issue_time, start >= complete_from)]
    days = (start + timedelta(days=offset) for offset in range((end - start).days))
    return [historical_feature_request(day, day >= complete_from) for day in days]


def build_day_ahead_price_features(prices: PriceSource, requests: Sequence[DeliveryDayFeatureRequest]) -> DataFrame[Features]:
    """Materialize point-in-time rows for the requested delivery days, once per physical quarter."""
    intervals = build_delivery_intervals(requests)
    return cast(DataFrame[Features], execute(
        build_day_ahead_features("prices", "delivery_intervals", "day_ahead_features", "request"),
        delivery_intervals=intervals, prices=prices))


def build_delivery_intervals(requests: Sequence[DeliveryDayFeatureRequest]) -> DataFrame[RequestedDeliveryIntervals]:
    if not requests:
        raise ValueError("At least one feature request is required")
    intervals = [delivery_quarters(request).with_columns(
        pl.lit(request.delivery_day).alias("delivery_date"),
        pl.lit(request.live).alias("live"),
        pl.lit(request.require_complete).alias("require_complete")) for request in requests]
    return RequestedDeliveryIntervals.validate(pl.concat(intervals))


def prepare_delivery_intervals(request_builder: Callable[..., list[DeliveryDayFeatureRequest]],
                               inputs: str | list[str], product: str) -> Pipeline:
    requests = f"{product}.delivery_day_feature_requests"
    return Pipeline([
        Node(request_builder, inputs, requests),
        table_node(build_delivery_intervals, requests, f"{product}.delivery_intervals"),
    ], namespace=PREPARE_DELIVERY_INTERVALS_NAMESPACE, prefix_datasets_with_namespace=False)


def select_prices_at_cutoffs(prices: PriceSource, quarters: DataFrame[RequestedDeliveryIntervals]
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


def join_price_and_calendar_features(prices: DataFrame[PriceFeatures], calendar: DataFrame[CalendarFeatures],
                             quarters: DataFrame[RequestedDeliveryIntervals]) -> DataFrame[Features]:
    """Join on physical delivery quarters and enforce each requested day's coverage."""
    rows = assemble_price_calendar(prices, calendar)
    required = quarters.filter(pl.col("require_complete")).select("delivery_utc")
    for checked in rows.join(required, on="delivery_utc", how="semi").partition_by("delivery_date"):
        day = checked["delivery_date"].item(0)
        require_static_features(cast(DataFrame[Features], checked), day, day + timedelta(days=1))
    return rows


@cache
def build_day_ahead_features(prices: str, quarters: str, output: str, partition: str) -> Pipeline:
    """Bind the shared feature operations to one workflow’s inputs and retained tables."""
    selected = f"{partition}.selected_prices"
    lags = f"{partition}.price_lag_matches"
    summaries = f"{partition}.historical_price_features"
    calendar = f"{partition}.calendar_features"
    return Pipeline([
        table_node(select_prices_at_cutoffs, [prices, "delivery_intervals"], selected),
        table_node(match_price_lags, [selected, "delivery_intervals"], lags),
        table_node(compute_price_lags_and_summaries, [selected, "delivery_intervals", lags], summaries),
        table_node(build_calendar_features, "delivery_intervals", calendar),
        table_node(join_price_and_calendar_features, [summaries, calendar, "delivery_intervals"], output),
    ], namespace=BUILD_DAY_AHEAD_FEATURES_NAMESPACE, inputs={"delivery_intervals": quarters}, prefix_datasets_with_namespace=False)


def feature_matrix(rows: DataFrame[Features] | DataFrame[TrainingRows], fields: Sequence[str]) -> FloatArray:
    """Select the frozen feature columns, mapping missing values to NaN."""
    return rows.select(fields).to_numpy().astype(np.float64, copy=False)


def delivery_quarters(request: DeliveryDayFeatureRequest) -> DataFrame[DeliveryQuarters]:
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


def require_lag_coverage(history: DataFrame[PriceHistory] | DataFrame[PriceVersions],
                         day: date, deadline: datetime) -> None:
    observed = {timestamp for timestamp, value in history.select("valid_utc", "price_eur_mwh").iter_rows() if value is not None}
    for lag in LAGS:
        lag_day = day - timedelta(days=lag)
        stop = lag_day + timedelta(days=1)
        require_quarters((timestamp for timestamp in quarters(lag_day, stop) if timestamp in observed),
                         lag_day, stop,
                         f"Eligible prices at {deadline.isoformat()} for delivery {day} (D-{lag})")
