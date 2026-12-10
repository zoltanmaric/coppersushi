"""Build a witnessed Observatory edition from the market archive."""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from kedro.pipeline import Pipeline, node, pipeline
import polars as pl

from coppersushi.pipelines.forecast_series import ForecastPoint, WitnessedSeries
from coppersushi.pipelines.interval_alignment import align_intervals
from coppersushi.pipelines.market_data.data_sources.editions import read_editions
from coppersushi.pipelines.market_data.resolution import PublishedPrice, SourcePolicy, Table, resolve_editions

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_SMARD = SourcePolicy(id="observatory-smard-v1", direct=("smard",), allow_spreads=False)
# The live series includes every saved edition, including the current S3 modification second.
_LATEST = datetime.max.replace(tzinfo=UTC)


@dataclass(frozen=True)
class MarketArchive:
    """The S3 archive from which to read committed publisher editions."""

    client: "S3Client"
    bucket: str


@dataclass(frozen=True)
class SmardEditions:
    """All archived SMARD editions read for one delivery day, including an empty archive."""

    day: date
    tables: Sequence[Table]


def read_smard_editions(archive: MarketArchive, forecast: WitnessedSeries) -> SmardEditions:
    tables = read_editions(archive.client, archive.bucket, forecast.date, _LATEST, publishers=_SMARD.publishers,
                           discover_from_edition=True)
    return SmardEditions(forecast.date, tables)


def resolve_observed_prices(editions: SmardEditions) -> list[PublishedPrice]:
    resolved = resolve_editions(editions.day, ("DE-LU",), _LATEST, _SMARD, editions.tables)
    return [price for price in resolved if isinstance(price, PublishedPrice)]


def align_witnessed_forecast(forecast: WitnessedSeries, prices: list[PublishedPrice]) -> WitnessedSeries:
    utc = pl.Datetime("us", "UTC")
    grid = pl.DataFrame({"delivery_utc": [p.utc for p in forecast.points]}, schema={"delivery_utc": utc})
    observations = pl.DataFrame(
        [(p.interval, float(p.price)) for p in prices],
        schema={"delivery_utc": utc, "actual": pl.Float64}, orient="row",
    )
    aligned = align_intervals(grid, observations)
    points = [ForecastPoint(utc=p.utc, q=p.q, actual=value)
              for p, value in zip(forecast.points, aligned["actual"], strict=True)]
    return WitnessedSeries(**forecast.model_dump(exclude={"points"}), points=points)


def create_pipeline() -> Pipeline:
    """Read eligible editions, resolve observed prices and align the witnessed curves."""
    return pipeline([
        node(read_smard_editions, ["market_archive", "witnessed_forecast"],
             "archived_smard_editions", name="read_smard_editions"),
        node(resolve_observed_prices, "archived_smard_editions",
             "observed_de_lu_prices", name="resolve_observed_prices"),
        node(align_witnessed_forecast, ["witnessed_forecast", "observed_de_lu_prices"],
             "observatory_edition", name="align_witnessed_forecast"),
    ])
