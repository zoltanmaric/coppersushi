"""Decode one day of SDAC curves from an archived EPEX Drupal response."""
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, TypedDict
from zoneinfo import ZoneInfo

import pandera.polars as pa
import polars as pl
from pydantic import BaseModel, ConfigDict, Field
from pandera.typing.polars import DataFrame

from coppersushi.pipelines.market_data.edition_models import UtcColumn
from coppersushi.pipelines.market_day import MarketDay

BERLIN = ZoneInfo("Europe/Berlin")
SIDES = ("demand", "supply")
Coordinate = Annotated[pl.Decimal, 38, 13]


class CurveRequest(BaseModel):
    """One SDAC market area and local delivery date."""

    model_config = ConfigDict(frozen=True)
    zone: str = Field(pattern=r"^[A-Z]{2}(?:-LU|[1-5])?$")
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


def decode_curves(bronze_response: bytes, request: CurveRequest) -> SilverCurves:
    """Validate the returned market and quarter labels before exposing either table."""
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

    intervals = day.intervals().to_pydatetime()
    by_period = {}
    for start in intervals:
        local = start.astimezone(BERLIN)
        by_period[f"{local.hour:02}Q{1 + local.minute // 15}"] = start
    if len(by_period) != len(intervals):
        raise ValueError(f"{requested_day}: repeated-hour EPEX period labels require verification")
    series = json.loads(charts["aggregated"], parse_float=Decimal, parse_int=Decimal)
    if not series:
        raise ValueError("No aggregated curves published")
    if set(series) != set(SIDES):
        raise ValueError(f"{requested_day}: unexpected curve sides {list(series)}")

    # Fixed-scale coordinates make equivalent JSON numbers hash identically.
    revision = hashlib.sha256(f"{request.zone}|{requested_day}|SDAC|15min\n".encode())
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
                revision.update(f"{period}|{side}|{order}|{x:.13f}|{y:.13f}\n".encode())
                rows.append((request.zone, start, side, order, x, y))
    schema = {k: v.type for k, v in CurvePoints.to_schema().dtypes.items() if k != "revision_sha256"}
    points = pl.DataFrame(rows, schema=schema, orient="row").with_columns(
        revision_sha256=pl.lit(revision.hexdigest())
    )
    updated = datetime.fromtimestamp(details["last_update_time"], tz=UTC)
    captures = pl.DataFrame([(requested_day, request.zone, updated,
                              hashlib.sha256(bronze_response).hexdigest(), revision.hexdigest())],
                            schema={k: v.type for k, v in CurveCapture.to_schema().dtypes.items()}, orient="row")
    return {"curve_points": CurvePoints.validate(points.sort(["interval", "source_order", "side"])), "curve_captures": CurveCapture.validate(captures)}
