"""Discover EPEX SDAC dates and zones, request curves and replay archived responses."""
import hashlib
from html.parser import HTMLParser
import logging
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TypedDict, get_args
from urllib.parse import urlencode
from urllib.request import Request

import polars as pl
from pandera.typing.polars import DataFrame
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, model_validator

from coppersushi.pipelines.market_data.epex_curves import (
    BERLIN, CurvePoints, CurveRequest, NoCurvesPublished, SilverCurves, decode_curves,
)
from coppersushi.pipelines.market_data.epex_replay import Attempts, Requests, Results, Revisions, frame
from coppersushi.pipelines.market_data.market_replay import PublisherProducts, curve_route
from coppersushi.pipelines.market_data.response_models import EpexZone
from coppersushi.pipelines.market_day import MarketDay

_URL = "https://www.epexspot.com/en/market-results"
_FILTERS = {"auction": "MRC", "data_mode": "aggregated", "modality": "Auction",
            "product": "15", "sub_modality": "DayAhead"}
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
    ),
}
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def discovery_request() -> Request:
    """Load the undated filter page. Its date picker defines the rolling window."""
    query = urlencode({**_FILTERS, "market_area": "DE-LU"})
    return Request(f"{_URL}?{query}", headers=_HEADERS)


def request(zone: str, day: MarketDay) -> Request:
    """The selected date must agree in the query and the Drupal form."""
    poll = CurveRequest.model_validate({"delivery_date": day.date, "zone": zone})
    d = poll.delivery_date
    query = urlencode({**_FILTERS, "market_area": poll.zone, "delivery_date": d.isoformat(),
                       "ajax_form": "1", "_wrapper_format": "drupal_ajax"})
    form = urlencode({"filters[delivery_date]": f"{d.day:02} {_MONTHS[d.month - 1]}. {d.year}",
                      "form_id": "market_data_filters_form", "_triggering_element_name": "submit_js"})
    return Request(f"{_URL}?{query}", data=form.encode(), headers=_HEADERS)


class EpexWindow(BaseModel):
    """Three consecutive Berlin delivery dates and the SDAC bidding zones offered."""

    model_config = ConfigDict(frozen=True)
    date_window: tuple[date, date, date]
    zones: tuple[EpexZone, ...]

    @model_validator(mode="after")
    def check_coverage(self) -> "EpexWindow":
        first, middle, last = self.date_window
        if middle != first + timedelta(days=1) or last != middle + timedelta(days=1):
            raise ValueError(f"Nonconsecutive EPEX window: {self.date_window}")
        expected = set(get_args(EpexZone))
        if set(self.zones) != expected or len(self.zones) != len(expected):
            raise ValueError(f"Incomplete or duplicate EPEX zones: {self.zones}, missing {expected - set(self.zones)}")
        return self


class _Period(BaseModel):
    """Drupal reports the newest date first as a Unix timestamp in milliseconds."""

    start: StrictInt
    end: StrictInt


class _Settings(BaseModel):
    DDPeriod: _Period


class _Filters(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.zones: list[str] = []
        self.checked: dict[str, str] = {}
        self.settings: list[str] = []
        self.in_settings = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = dict(attrs)
        if tag == "script":
            self.in_settings = fields.get("data-drupal-selector") == "drupal-settings-json"
        if tag == "input":
            name = fields.get("name") or ""
            value = fields.get("value") or ""
            if name == "filters[market_area]":
                self.zones.append(value)
            elif "checked" in fields:
                self.checked[name] = value

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.in_settings = False

    def handle_data(self, data: str) -> None:
        if self.in_settings:
            self.settings.append(data)


def parse_window(body: bytes) -> EpexWindow:
    """Reject a different product or incomplete page before scheduling any polls."""
    page = _Filters()
    page.feed(body.decode("utf-8"))
    page.close()
    for name, value in _FILTERS.items():
        selected = page.checked.get(f"filters[{name}]")
        if selected != value:
            raise ValueError(f"Expected EPEX {name}={value}, received {selected!r}")
    if len(page.settings) != 1:
        raise ValueError(f"Expected one EPEX settings block, received {len(page.settings)}")
    period = _Settings.model_validate_json(page.settings[0]).DDPeriod
    try:
        first = datetime.fromtimestamp(period.end / 1000, tz=BERLIN).date()
        last = datetime.fromtimestamp(period.start / 1000, tz=BERLIN).date()
    except (OSError, OverflowError) as error:
        raise ValueError(f"Invalid DDPeriod: {period}") from error
    return EpexWindow.model_validate({"date_window": (first, first + timedelta(days=1), last),
                                      "zones": page.zones})


class Receipt(CurveRequest):
    """Location and integrity evidence for an archived HTTP response."""

    received_at: AwareDatetime
    http_status: int
    file: str
    sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Archive(EpexWindow):
    """Discovery window and chronological requests from one collection run."""

    captures: list[Receipt]
    attempts: list[Receipt] | None = None


class DecodedAttempts(TypedDict):
    results: DataFrame[Results]
    points: DataFrame[CurvePoints]


def _archive(variable: str) -> Archive:
    return Archive.model_validate_json(Path(os.environ[variable]).read_bytes())


def discover_window(route: DataFrame[PublisherProducts]) -> DataFrame[Requests]:
    """Recover the three delivery days and all zones observed by the collector."""
    curve_route(route)
    archive = _archive("EPEX_CURRENT")
    rows = [(day, zone) for day in archive.date_window for zone in archive.zones]
    return frame(Requests, rows)


def replay_bronze(requests: DataFrame[Requests]) -> DataFrame[Attempts]:
    """Index the original response and each subsequent attempt for the requested keys."""
    rows = []
    counts: dict[tuple[date, str], int] = {}
    archive = _archive("EPEX_CURRENT")
    for poll in sorted(archive.captures if archive.attempts is None else archive.attempts, key=lambda p: p.received_at):
        key = poll.delivery_date, poll.zone
        counts[key] = counts.get(key, 0) + 1
        rows.append((*key, counts[key], poll.received_at, poll.http_status, poll.file, poll.sha256))
    attempts = frame(Attempts, rows)
    return Attempts.validate(attempts.join(requests, on=["delivery_date", "zone"], how="semi"))


def _decode(root: Path, receipt: Receipt) -> SilverCurves:
    path = (root / receipt.file).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Capture outside archive")
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != receipt.sha256:
        raise ValueError("Bronze checksum mismatch")
    if receipt.http_status != 200:
        raise ValueError(f"HTTP {receipt.http_status}")
    return decode_curves(body, receipt)


def read_prior_revisions(requests: DataFrame[Requests]) -> DataFrame[Revisions]:
    """Decode overlapping market days from the previous collection."""
    keys = set(requests.iter_rows())
    rows = []
    root = Path(os.environ["EPEX_PREVIOUS"]).parent
    for poll in _archive("EPEX_PREVIOUS").captures:
        if (poll.delivery_date, poll.zone) in keys:
            try:
                capture = _decode(root, poll)["curve_captures"]
            except NoCurvesPublished as error:
                logging.info("No prior revision for %s %s (%s): %s", poll.delivery_date, poll.zone, poll.sha256, error)
                continue
            rows.append((poll.delivery_date, poll.zone, capture.item(0, "revision_sha256")))
    return frame(Revisions, rows)


def decode_attempts(attempts: DataFrame[Attempts]) -> DecodedAttempts:
    """Validate each saved response independently and keep the reason for each failure."""
    root = Path(os.environ["EPEX_CURRENT"]).parent
    outcomes: list[tuple] = []
    tables: list[DataFrame[CurvePoints]] = []
    for row in attempts.iter_rows(named=True):
        poll = Receipt.model_validate(row)
        key = poll.delivery_date, poll.zone, row["attempt"], poll.received_at, poll.sha256
        try:
            decoded = _decode(root, poll)
        except (ValueError, KeyError, TypeError, OSError, IndexError, OverflowError) as error:
            outcomes.append((*key, None, None, 0, str(error)))
            continue
        capture = decoded["curve_captures"]
        points = decoded["curve_points"]
        tables.append(points)
        outcomes.append((*key, capture.item(0, "source_updated_at"),
                         capture.item(0, "revision_sha256"), points.height, None))
        logging.info("Decoded %s %s, %d points", poll.delivery_date, poll.zone, points.height)
    return {"results": frame(Results, outcomes), "points": CurvePoints.validate(pl.concat(tables)) if tables else frame(CurvePoints, [])}
