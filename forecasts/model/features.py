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
from forecasts.inputs.selection import InputReader, PriceHistoryReader
from forecasts.market import cutoff, issue_deadline, quarters, require_quarters
from forecasts.model.calendar import assemble_price_calendar
from forecasts.model.contracts import FloatArray
from forecasts.model.coverage import require_static_features
from forecasts.config import LAGS
from forecasts.model.operations import execute, table_node
from forecasts.model.price_features import assemble_lag_features, match_lags
from forecasts.model.tables import Features, TrainingRows


def build_features(reader: PriceHistoryReader, start: date, end: date, *,
                   complete_from: date) -> DataFrame[Features]:
    """Build features at each day's issue cutoff, requiring coverage from complete_from inclusive."""
    if start >= end:
        raise ValueError("Feature start must precede end")
    days = (start + timedelta(days=offset) for offset in range((end - start).days))
    rows = Features.validate(pl.concat([
        build_day_features(reader, day, require_complete=day >= complete_from)
        for day in days
    ]))
    checked = cast(DataFrame[Features], rows.filter(pl.col("delivery_date") >= complete_from))
    require_static_features(checked, max(start, complete_from), end)
    return rows


def build_day_features(reader: PriceHistoryReader, day: date, live: bool = False,
                       issue_time: datetime | None = None, *,
                       require_complete: bool = False) -> DataFrame[Features]:
    """Build one day from eligible prices, using the actual issue time in live mode."""
    issue = FeatureIssue(day, issue_deadline(day, live, issue_time), live, require_complete)
    return cast(DataFrame[Features], execute(day_feature_operation(), reader=reader, issue=issue))


@dataclass(frozen=True)
class FeatureIssue:
    day: date
    deadline: datetime
    live: bool
    require_complete: bool


def replay_issue(day: date, require_complete: bool) -> FeatureIssue:
    return FeatureIssue(day, cutoff(day), False, require_complete)


def feature_matrix(rows: DataFrame[Features] | DataFrame[TrainingRows], fields: Sequence[str]) -> FloatArray:
    """Select the frozen feature columns, mapping missing values to NaN."""
    return rows.select(fields).to_numpy().astype(np.float64, copy=False)


def delivery_quarters(issue: FeatureIssue) -> list[datetime]:
    """Physical UTC intervals belonging to the local delivery day."""
    return list(quarters(issue.day, issue.day + timedelta(days=1)))


def select_observations(reader: PriceHistoryReader, issue: FeatureIssue) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    """Keep the original revision evidence supplied by the snapshot reader."""
    earliest = issue.day - timedelta(days=max(LAGS))
    observations: DataFrame[PriceVersions] | DataFrame[PriceHistory]
    if isinstance(reader, InputReader):
        observations = reader.price_versions(issue.day, issue.deadline, live=issue.live, earliest_day=earliest)
    else:
        observations = reader.price_history(issue.day, issue.deadline, live=issue.live, earliest_day=earliest)
    if issue.require_complete:
        require_lag_coverage(observations, issue.day, issue.deadline)
    return observations


def validate_day_features(rows: DataFrame[Features], issue: FeatureIssue) -> DataFrame[Features]:
    if issue.require_complete:
        require_static_features(rows, issue.day, issue.day + timedelta(days=1))
    return rows


@cache
def day_feature_operation() -> Pipeline:
    return Pipeline([
        table_node(select_observations, ["reader", "issue"], "selected_price_revisions"),
        Node(delivery_quarters, "issue", "delivery_quarters"),
        table_node(match_lags, ["selected_price_revisions", "delivery_quarters"], "lag_revisions"),
        table_node(assemble_lag_features, ["selected_price_revisions", "delivery_quarters", "lag_revisions"], "price_features"),
        table_node(assemble_price_calendar, "price_features", "calendar_features"),
        table_node(validate_day_features, ["calendar_features", "issue"], "model_inputs"),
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
