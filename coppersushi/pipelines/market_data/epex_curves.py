"""Decode one day of SDAC curves from an archived EPEX Drupal response."""
import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, TypedDict
from zoneinfo import ZoneInfo

import pandera.polars as pa
import polars as pl
from pydantic import BaseModel, ConfigDict
from pandera.typing.polars import DataFrame

from coppersushi.pipelines.market_data.edition_models import UtcColumn
from coppersushi.pipelines.market_data.response_models import EpexZone
from coppersushi.pipelines.market_day import MarketDay

BERLIN = ZoneInfo("Europe/Berlin")
SIDES = ("demand", "supply")
Coordinate = Annotated[pl.Decimal, 38, 13]


class NoCurvesPublished(ValueError):
    """EPEX returned an empty aggregate for an otherwise valid market request."""


class CurveRequest(BaseModel):
    """One SDAC market area and local delivery date."""

    model_config = ConfigDict(frozen=True)
    zone: EpexZone
    delivery_date: date


class CurvePoints(pa.DataFrameModel):
    """Ordered vertices of each side of a quarter-hour curve in one capture."""

    zone: str
    interval: UtcColumn
    side: Annotated[pl.Enum, SIDES]
    source_order: pl.UInt32
    volume_mwh: Coordinate
    price_eur_mwh: Coordinate
    revision_sha256: str

    class Config:
        strict = True
        unique = ["revision_sha256", "zone", "interval", "side", "source_order"]


class CurveCapture(pa.DataFrameModel):
    """Publisher metadata shared by every curve in one raw response."""

    delivery_date: pl.Date
    zone: str
    source_updated_at: UtcColumn
    capture_sha256: str = pa.Field(unique=True)
    revision_sha256: str

    class Config:
        strict = True


class SilverCurves(TypedDict):
    curve_points: DataFrame[CurvePoints]
    curve_captures: DataFrame[CurveCapture]


def quarter_labels(day: MarketDay) -> dict[str, datetime]:
    """Map unique EPEX quarter labels to delivery instants."""
    intervals = day.intervals().to_pydatetime()
    by_period = {}
    for start in intervals:
        local = start.astimezone(BERLIN)
        by_period[f"{local.hour:02}Q{1 + local.minute // 15}"] = start
    if len(by_period) != len(intervals):
        raise ValueError(f"{day.date}: repeated-hour EPEX period labels require verification")
    return by_period


def curve_revision(request: CurveRequest,
                   vertices: Iterable[tuple[str, datetime, str, int, Decimal, Decimal]]) -> str:
    """Hash side-major vertices on a fixed scale independent of JSON formatting."""
    periods = {start: label for label, start in quarter_labels(MarketDay(request.delivery_date, BERLIN)).items()}
    revision = hashlib.sha256(f"{request.zone}|{request.delivery_date}|SDAC|15min\n".encode())
    for _, start, side, order, x, y in vertices:
        revision.update(f"{periods[start]}|{side}|{order}|{x or 0:.13f}|{y or 0:.13f}\n".encode())
    return revision.hexdigest()


def decode_curves(bronze_response: bytes, request: CurveRequest) -> SilverCurves:
    """Validate the returned market and quarter labels before exposing either table."""
    try:
        return _decode(bronze_response, request)
    except (KeyError, TypeError, IndexError, AttributeError, OSError, OverflowError) as error:
        raise ValueError(f"{request.delivery_date} {request.zone}: invalid EPEX chart: {error}") from error


def _decode(bronze_response: bytes, request: CurveRequest) -> SilverCurves:
    requested_day = request.delivery_date
    charts, = (cmd["settings"]["charts"] for cmd in json.loads(bronze_response)
               if cmd["command"] == "settings" and "charts" in cmd["settings"])
    details = json.loads(charts["details"])
    day = MarketDay(requested_day, BERLIN)
    expected = {"auctionName": "SDAC", "market_area": request.zone, "product": 15,
                "modality_method": "Auction", "sub_modality_method": "DayAhead",
                "currency": "€", "delivery_dates": [int(day.start_time_utc.timestamp())]}
    for field, value in expected.items():
        if details[field] != value:
            raise ValueError(f"{requested_day}: expected {field}={value!r}, received {details[field]!r}")

    by_period = quarter_labels(day)
    series = json.loads(charts["aggregated"], parse_float=Decimal, parse_int=Decimal)
    if series == []:
        raise NoCurvesPublished("No aggregated curves published")
    if not isinstance(series, dict):
        raise ValueError(f"{requested_day}: invalid curves type {type(series).__name__}")
    if set(series) != set(SIDES):
        raise ValueError(f"{requested_day}: unexpected curve sides {list(series)}")

    rows = []
    for side in SIDES:
        periods = series[side]["data"]
        if periods.keys() != by_period.keys():
            raise ValueError(f"{requested_day} {side}: unexpected period set {periods.keys() ^ by_period.keys()}")
        for period, start in by_period.items():
            local = start.astimezone(BERLIN)
            end = (start + timedelta(minutes=15)).astimezone(BERLIN)
            label = f"{local:%d %B %Y} ({local:%H:%M} - {end:%H:%M})"
            short_end_label = f"{local:%d %B %Y} ({local:%H:%M} - {end.hour}:{end:%M})"
            if not periods[period]:
                raise ValueError(f"{requested_day} {side} {period}: empty curve")
            for order, point in enumerate(periods[period]):
                x, y = point["x"], point["y"]
                if point["dateTime"] not in (label, short_end_label) or not all(
                    isinstance(v, Decimal) and v.is_finite() and int(v.as_tuple().exponent) >= -13
                    and v.adjusted() < 25 for v in (x, y)
                ):
                    raise ValueError(f"{requested_day} {side} {period} point {order}: invalid label or coordinates")
                rows.append((request.zone, start, side, order, x, y))
    revision = curve_revision(request, rows)
    schema = {k: v.type for k, v in CurvePoints.to_schema().dtypes.items() if k != "revision_sha256"}
    points = pl.DataFrame(rows, schema=schema, orient="row").with_columns(
        revision_sha256=pl.lit(revision)
    )
    if type(details["last_update_time"]) is not int:
        raise ValueError(f"{requested_day}: invalid EPEX update timestamp")
    updated = datetime.fromtimestamp(details["last_update_time"], tz=UTC)
    captures = pl.DataFrame([(requested_day, request.zone, updated,
                              hashlib.sha256(bronze_response).hexdigest(), revision)],
                            schema={k: v.type for k, v in CurveCapture.to_schema().dtypes.items()}, orient="row")
    return {"curve_points": CurvePoints.validate(points.sort(["interval", "source_order", "side"])), "curve_captures": CurveCapture.validate(captures)}
