from datetime import UTC, datetime, timedelta

import pandas as pd
import polars as pl
import pytest

from coppersushi.pipelines.interval_alignment import align_intervals, align_pandas_intervals


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_aligns_series_in_grid_order_and_leaves_gaps(engine: str) -> None:
    start = datetime(2026, 10, 25, 0, tzinfo=UTC)
    repeated_hour = start + timedelta(hours=1)
    grid = pl.DataFrame({"start": [repeated_hour, start, start], "zone": ["DE", "FR", "DE"]})
    prices = pl.DataFrame({"start": [start, start + timedelta(days=1), repeated_hour],
                           "zone": ["DE", "DE", "DE"], "price": [0, 3, -1]})
    if engine == "pandas":
        frame = grid.to_pandas()
        result = align_pandas_intervals(frame, prices.to_pandas(), interval="start", series_keys=["zone"])
        pd.testing.assert_frame_equal(result[frame.columns], frame)
        assert result["price"].iloc[0] == -1
        assert pd.isna(result["price"].iloc[1])
        assert result["price"].iloc[2] == 0
        return
    aligned = align_intervals(grid, prices, interval="start", series_keys=["zone"])
    assert aligned.select(grid.columns).equals(grid)
    assert aligned["price"].to_list() == [-1, None, 0]


def test_requires_unique_non_null_utc_keys() -> None:
    time = datetime(2026, 1, 1, tzinfo=UTC)
    grid = pl.DataFrame({"delivery_utc": [time]})
    duplicates = pl.concat([grid, grid])
    for left, right in ((grid, duplicates), (duplicates, grid)):
        with pytest.raises(pl.exceptions.ComputeError, match="1:1"):
            align_intervals(left, right)
    with pytest.raises(ValueError, match="null"):
        align_intervals(grid, grid.clear(1))
    with pytest.raises(ValueError, match="UTC"):
        align_intervals(grid, grid.with_columns(pl.col("delivery_utc").dt.replace_time_zone(None)))


def test_different_precision_never_rounds_a_key_into_a_match() -> None:
    grid = pl.DataFrame({"delivery_utc": [datetime(2026, 1, 1, tzinfo=UTC)]})
    observations = grid.cast({"delivery_utc": pl.Datetime("ns", "UTC")}).with_columns(
        pl.col("delivery_utc") + pl.duration(nanoseconds=1), pl.lit(4).alias("value"))
    result = align_intervals(grid, observations)
    assert result["value"].to_list() == [None]
    assert result.schema["delivery_utc"] == grid.schema["delivery_utc"]
