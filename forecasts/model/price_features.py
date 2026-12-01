"""Price lag and daily summary transforms on the market's local clock."""
from collections.abc import Sequence
from datetime import datetime

import pandera.polars as pa
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.inputs.prices import PriceHistory, PriceVersions, UTC
from forecasts.config import LAGS, PRICE_FEATURES, SUMMARY_DAYS


class QuarterFeatures(pa.DataFrameModel):
    """Feature values keyed by physical delivery quarter."""
    delivery_utc: UTC = pa.Field(unique=True)
    class Config:
        strict = True


class DeliveryQuarters(QuarterFeatures):
    """Physical delivery quarters and the information available as of one forecast cutoff."""
    information_cutoff_utc: UTC


class PriceFeatures(QuarterFeatures):
    """Price lags and daily summaries on the German local calendar."""
    price_lag_1: float = pa.Field(nullable=True)
    price_lag_2: float = pa.Field(nullable=True)
    price_lag_7: float = pa.Field(nullable=True)
    price_lag_14: float = pa.Field(nullable=True)
    price_day_1_mean: float = pa.Field(nullable=True)
    price_day_1_min: float = pa.Field(nullable=True)
    price_day_1_max: float = pa.Field(nullable=True)
    price_day_7_mean: float = pa.Field(nullable=True)
    price_day_7_min: float = pa.Field(nullable=True)
    price_day_7_max: float = pa.Field(nullable=True)


def build_price_features(prices: DataFrame[PriceHistory], delivery: Sequence[datetime] | DataFrame[DeliveryQuarters]) -> DataFrame[PriceFeatures]:
    """Build local-clock lags and daily summaries from already eligible prices.

    Repeated clock quarters are averaged; nonexistent quarters remain missing.
    Daily summaries count both physical quarters on an autumn clock change.
    """
    matches = match_lags(prices, delivery)
    return assemble_lag_features(prices, delivery, matches)


class LagValues(pa.DataFrameModel):
    """Eligible physical observations contributing to a delivery quarter's lag."""
    delivery_utc: UTC
    lag_days: int = pa.Field(isin=list(LAGS))
    valid_utc: UTC
    price_eur_mwh: float

    class Config:
        strict = True
        unique = ["delivery_utc", "lag_days", "valid_utc"]


class LagRevisions(LagValues):
    """Physical lag observations linked to their selected source revision."""
    version_id: str
    raw_key: str


def match_lags(prices: DataFrame[PriceVersions] | DataFrame[PriceHistory],
               delivery: Sequence[datetime] | DataFrame[DeliveryQuarters]) -> DataFrame[LagRevisions] | DataFrame[LagValues]:
    """Match physical quarters, retaining source identifiers when the reader provides them."""
    history = _local_clock(prices.filter(pl.col("price_eur_mwh").is_not_null()), "valid_utc")
    grid = _delivery_grid(delivery).join(pl.DataFrame({"lag_days": list(LAGS)}), how="cross")
    grid = grid.with_columns((pl.col("_day") - pl.duration(days=pl.col("lag_days"))).cast(pl.Date))
    matches = grid.join(history, on=["_day", "_quarter"], how="inner").sort("delivery_utc", "lag_days", "valid_utc")
    if "version_id" in prices.columns:
        return LagRevisions.validate(matches.select(*LagRevisions.to_schema().columns))
    return LagValues.validate(matches.select(*LagValues.to_schema().columns))


def _delivery_grid(delivery: Sequence[datetime] | DataFrame[DeliveryQuarters]) -> pl.DataFrame:
    timestamps = (delivery.select("delivery_utc") if isinstance(delivery, pl.DataFrame) else
                  pl.DataFrame({"delivery_utc": delivery}, schema={"delivery_utc": pl.Datetime("us", "UTC")}))
    return _local_clock(timestamps, "delivery_utc")


def assemble_lag_features(prices: DataFrame[PriceVersions] | DataFrame[PriceHistory], delivery: Sequence[datetime] | DataFrame[DeliveryQuarters],
                          matches: DataFrame[LagValues] | DataFrame[LagRevisions]) -> DataFrame[PriceFeatures]:
    """Average all physical matches per lag and summarize each eligible local day."""
    clock = matches.group_by("delivery_utc").agg([
        pl.col("price_eur_mwh").filter(pl.col("lag_days") == days).mean().alias(f"price_lag_{days}")
        for days in LAGS])
    history = _local_clock(prices.filter(pl.col("price_eur_mwh").is_not_null()), "valid_utc")
    daily = history.group_by("_day").agg(
        # Reduce each day in physical-quarter order across processes and worker counts.
        pl.col("price_eur_mwh").sort_by("valid_utc").implode().list.mean().alias("mean"), pl.col("price_eur_mwh").min().alias("min"),
        pl.col("price_eur_mwh").max().alias("max"))
    result = _delivery_grid(delivery).join(clock, on="delivery_utc", how="left", maintain_order="left")
    for days in SUMMARY_DAYS:
        earlier = daily.with_columns((pl.col("_day") + pl.duration(days=days)).cast(pl.Date))
        result = result.join(earlier.rename({s: f"price_day_{days}_{s}" for s in ("mean", "min", "max")}),
                             on="_day", how="left", maintain_order="left")
    return PriceFeatures.validate(result.select("delivery_utc", *PRICE_FEATURES))


def _local_clock(frame: pl.DataFrame, timestamp: str) -> pl.DataFrame:
    local = pl.col(timestamp).dt.convert_time_zone("Europe/Berlin")
    return frame.with_columns(local.dt.date().alias("_day"),
        (local.dt.hour().cast(pl.Int16) * 4 + local.dt.minute() // 15).alias("_quarter"))
