"""Score the published model and reference against a frozen truth snapshot."""

from dataclasses import dataclass
from datetime import date
from typing import cast

from kedro.pipeline import Pipeline, node, pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from coppersushi.pipelines.interval_alignment import align_intervals
from forecasts.daily import QuarterForecast
from forecasts.evaluation.scoring import metrics
from forecasts.inputs.input_types import SnapshotId
from forecasts.inputs.prices import latest_versions
from forecasts.inputs.schemas import PriceVersions


@dataclass(frozen=True)
class IssuedQuartersWithActuals:
    """Published quantiles and realised prices in the same UTC quarter order."""

    forecasts: list[QuarterForecast]
    actuals: list[float]


def create_pipeline() -> Pipeline:
    """Select truth, match the issued quarters and score both published methods."""
    return pipeline([
        node(latest_versions, "truth_price_revisions", "latest_truth_prices", name="select_latest_truth_prices"),
        node(match_issued_quarters,
             ["issued_forecast_quarters", "latest_truth_prices", "issued_delivery_date", "truth_snapshot_id"],
             "issued_quarters_with_actuals", name="match_issued_quarters"),
        node(score_issued_quarters, ["issued_quarters_with_actuals", "issued_delivery_date"],
             "issued_forecast_scores", name="score_issued_quarters"),
    ])


def match_issued_quarters(forecasts: list[QuarterForecast], actuals: DataFrame[PriceVersions],
                          day: date, snapshot_id: SnapshotId) -> IssuedQuartersWithActuals:
    """Match the edition by UTC quarter and fail if any realised price is missing."""
    grid = pl.DataFrame({"delivery_utc": [quarter.delivery_utc for quarter in forecasts]},
                        schema={"delivery_utc": pl.Datetime("us", "UTC")})
    prices = actuals.select(pl.col("valid_utc").alias("delivery_utc"), "price_eur_mwh")
    values = align_intervals(grid, prices)["price_eur_mwh"].to_list()
    missing = [quarter.delivery_utc.isoformat()
               for quarter, value in zip(forecasts, values, strict=True) if value is None]
    if missing:
        raise ValueError(f"{day}: truth snapshot {snapshot_id} lacks {len(missing)} outcomes, first {missing[0]}")
    return IssuedQuartersWithActuals(forecasts, cast(list[float], values))


def score_issued_quarters(matched: IssuedQuartersWithActuals, day: date) -> dict[str, float | int]:
    """Compute each method's metrics on the same realised delivery quarters."""
    days = [day] * len(matched.forecasts)
    model = metrics(matched.actuals, [quarter.prices for quarter in matched.forecasts], days)
    reference = metrics(matched.actuals, [quarter.reference for quarter in matched.forecasts], days)
    return {
        **{f"prices.{name}": value for name, value in model.items()},
        **{f"reference.{name}": value for name, value in reference.items()},
    }
