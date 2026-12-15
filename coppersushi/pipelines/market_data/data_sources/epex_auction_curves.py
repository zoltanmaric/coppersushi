"""Replay archived EPEX polls, preserving the original dates and response identities."""
import hashlib
import logging
import os
from datetime import date
from typing import TypedDict
from pathlib import Path

import polars as pl
from pandera.typing.polars import DataFrame
from pydantic import AwareDatetime, BaseModel, Field

from coppersushi.pipelines.market_data.epex_curves import CurvePoints, CurveRequest, SilverCurves, decode_curves
from coppersushi.pipelines.market_data.market_replay import PublisherProducts, curve_route
from coppersushi.pipelines.market_data.epex_replay import Attempts, Requests, Results, Revisions, frame


class Receipt(CurveRequest):
    """Location and integrity evidence for an archived HTTP response."""

    received_at: AwareDatetime
    http_status: int
    file: str
    sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Archive(BaseModel):
    """Discovery window and chronological requests from one collection run."""

    date_window: list[date]
    zones: list[str]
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
    if len(set(archive.date_window)) != 3 or not archive.zones:
        raise ValueError("Incomplete EPEX discovery window")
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
            capture = _decode(root, poll)["curve_captures"]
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
