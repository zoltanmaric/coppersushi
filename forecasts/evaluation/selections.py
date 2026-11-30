"""Write the price history returned to a backtest stage as a run artifact."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import polars as pl
import pyarrow.parquet as pq
from pandera.typing.polars import DataFrame

from forecasts.inputs.price_selections import PriceSelections
from forecasts.inputs.prices import PriceHistory
from forecasts.inputs.selection import InputReader
from forecasts.market import quarters


class SelectionRecorder:
    """Serve model price history and retain the exact snapshot revisions used."""

    def __init__(self, reader: InputReader, writer: pq.ParquetWriter, history_start: date) -> None:
        self.reader = reader
        self.writer = writer
        self.history_start = history_start
        self.written: set[tuple[date, datetime, bool, date | None]] = set()

    def price_history(self, day: date, deadline: datetime, *, live: bool = False,
                      earliest_day: date | None = None) -> DataFrame[PriceHistory]:
        revisions = self.reader.price_revisions(day, deadline, live=live, earliest_day=earliest_day)
        request = (day, deadline, live, earliest_day)
        grid = pl.DataFrame({"valid_utc": list(quarters(earliest_day or self.history_start, day))},
                            schema={"valid_utc": pl.Datetime("us", "UTC")})
        rows = grid.join(revisions, on="valid_utc", how="full", coalesce=True, maintain_order="right_left")
        missing = rows.filter(pl.col("version_id").is_null())["valid_utc"]
        rejections = self.reader.rejected_price_reasons(missing, deadline, live=live)
        rows = rows.join(rejections, on="valid_utc", how="left", maintain_order="left").with_columns(
            pl.lit(day).alias("request_day"),
            pl.lit(deadline).dt.convert_time_zone("UTC").alias("cutoff_utc"),
            pl.lit("receipt_required" if live else "historical").alias("policy"),
            (pl.col("valid_utc") + pl.duration(minutes=15)).alias("end_utc"),
            pl.when(pl.col("version_id").is_null()).then(pl.col("rejection").fill_null("no snapshot revision"))
            .when(pl.col("price_eur_mwh").is_null()).then(pl.lit("selected value missing"))
            .otherwise(None).alias("missing_reason"))
        selected = PriceSelections.validate(rows.select(PriceSelections.to_schema().columns.keys()))
        if request not in self.written:
            self.writer.write_table(selected.sort("valid_utc").to_arrow())
            self.written.add(request)
        return PriceHistory.validate(selected.filter(pl.col("version_id").is_not_null())
                                     .select("valid_utc", "price_eur_mwh"))


@contextmanager
def record_selections(reader: InputReader, output: Path, stage: Literal["features", "fit"],
                      history_start: date) -> Iterator[SelectionRecorder]:
    """Close each stage's Parquet file on failure so preceding reads remain inspectable."""
    folder = output / "selections"
    folder.mkdir(parents=True, exist_ok=True)
    schema = pl.DataFrame(schema={
        name: column.dtype.type for name, column in PriceSelections.to_schema().columns.items()
    }).to_arrow().schema
    with pq.ParquetWriter(folder / f"{stage}.parquet", schema, compression="zstd") as writer:
        yield SelectionRecorder(reader, writer, history_start)
