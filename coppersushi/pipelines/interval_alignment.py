"""Align observations to the physical UTC intervals requested by a consumer."""

from collections.abc import Sequence

import pandas as pd
import polars as pl


def align_intervals(grid: pl.DataFrame, observations: pl.DataFrame, *,
                    interval: str = "delivery_utc", series_keys: Sequence[str] = ()) -> pl.DataFrame:
    """Attach observations to each grid row in its original order.

    Each side must have one row per non-null (UTC interval, series keys).
    Extra observations are ignored. Missing observations leave null values.
    """
    keys = [interval, *series_keys]
    for name, frame in (("grid", grid), ("observations", observations)):
        dtype = frame.schema[interval]
        if not isinstance(dtype, pl.Datetime) or dtype.time_zone != "UTC":
            raise ValueError(f"{name}.{interval} must be a UTC datetime, got {dtype}")
        if any(frame.select(keys).null_count().row(0)):
            raise ValueError(f"{name} contains null interval or series keys")
    left_dtype, right_dtype = grid.schema[interval], observations.schema[interval]
    if left_dtype != right_dtype:
        # Match at the finer precision: sub-microsecond observations must never match by rounding.
        assert isinstance(left_dtype, pl.Datetime) and isinstance(right_dtype, pl.Datetime)
        units = ["ms", "us", "ns"]
        finer = max((left_dtype, right_dtype), key=lambda dt: units.index(dt.time_unit))
        grid = grid.with_columns(pl.col(interval).cast(finer))
        observations = observations.with_columns(pl.col(interval).cast(finer))
    result = grid.join(observations, on=keys, how="left", validate="1:1", maintain_order="left")
    return result.with_columns(pl.col(interval).cast(left_dtype)) if left_dtype != right_dtype else result


def align_pandas_intervals(grid: pd.DataFrame, observations: pd.DataFrame, *,
                           interval: str = "delivery_utc", series_keys: Sequence[str] = ()) -> pd.DataFrame:
    """Apply the exact UTC interval alignment contract to pandas tables."""
    keys = [interval, *series_keys]
    for name, frame in (("grid", grid), ("observations", observations)):
        dtype = frame[interval].dtype
        if not isinstance(dtype, pd.DatetimeTZDtype) or str(dtype.tz) != "UTC":
            raise ValueError(f"{name}.{interval} must be a UTC datetime, got {dtype}")
        if frame[keys].isna().any().any():
            raise ValueError(f"{name} contains null interval or series keys")
    return grid.merge(observations, on=keys, how="left", sort=False, validate="one_to_one")
