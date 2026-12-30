"""Resume publisher polls from immutable daily windows and per-scope archive checkpoints."""
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Literal
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import UUID, uuid4

from pydantic import BaseModel

from coppersushi.pipelines.data_sources.s3 import put_once, select_once
from coppersushi.pipelines.market_data.data_sources.collect_market_editions import collect_polls, resume_edition
from coppersushi.pipelines.market_data.data_sources.epex_auction_curves import EpexWindow, discovery_request, parse_window
from coppersushi.pipelines.market_data.data_sources.publisher_cooldown import check_ready, save_retry_after
from coppersushi.pipelines.market_data.polling import MarketScope, ScheduledPoll, publisher_scopes
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, Poll, publisher_dataset

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class CoverageOverdue(RuntimeError):
    """The scheduled pass could not collect all required scopes by their deadline."""


class CoverageGap(BaseModel):
    """Scope evidence for unavailable dates and gaps blocked by a publisher cooldown."""

    delivery_day: date
    zones: tuple[MarketScope, ...]
    reason: Literal["window overdue", "publisher cooldown", "window expired"]
    attempt: UUID | None


class CoverageReport(BaseModel):
    """Both unpolled gaps and individual failures can occur in one scheduled pass."""

    gaps: tuple[CoverageGap, ...]
    failed_attempts: tuple[UUID, ...]


def poll_cooldowns(client: "S3Client", bucket: str, tick: ScheduledPoll, attempts: tuple[UUID, ...]) -> tuple[UUID, ...]:
    """Discovery stores HTML instead of a market response. Verify either archive before deferring."""
    if tick.publisher != "epex" or not attempts:
        return attempts
    prefix = f"market-data/polls/epex/{tick.auction_day}/discovery/"
    archived = _keys(client, bucket, prefix)
    return tuple(attempt for attempt in attempts if f"{prefix}{attempt}.html" not in archived)


def _delivery(tick: ScheduledPoll, day: date) -> str:
    return f"market-data/polls/{tick.publisher}/deliveries/{day}/"


def _prefix(tick: ScheduledPoll, day: date) -> str:
    return _delivery(tick, day) + tick.refresh(day).isoformat() + "/"


def _covered(tick: ScheduledPoll, day: date, keys: set[str]) -> frozenset[str]:
    """Only final checkpoints count, across all refreshes for this delivery."""
    prefix = _delivery(tick, day)
    return frozenset(key.rsplit("/", 1)[-1] for key in keys
                     if key.removeprefix(prefix).count("/") == 1)


def overdue(client: "S3Client", bucket: str, tick: ScheduledPoll, *, cooldown: UUID | None = None,
            awaiting: bool = False, failures: tuple[UUID, ...] = ()) -> None:
    """Signal only missing markets, even when no individual HTTP request was possible."""
    gaps = []
    for day in tick.days():
        if tick.local < tick.deadline(day):
            continue
        if awaiting and day == tick.days()[0]:
            gaps.append(CoverageGap(delivery_day=day, zones=publisher_scopes(tick.publisher),
                                    reason="window overdue", attempt=None))
        elif cooldown:
            completed = _covered(tick, day, _keys(client, bucket, _delivery(tick, day)))
            zones = tuple(z for z in publisher_scopes(tick.publisher) if z not in completed)
            if zones:
                gaps.append(CoverageGap(delivery_day=day, zones=zones, reason="publisher cooldown", attempt=cooldown))
    if gaps:
        raise CoverageOverdue(CoverageReport(gaps=tuple(gaps), failed_attempts=failures).model_dump_json())


class PassResult(BaseModel):
    """Attempts made by this tick and dates still awaiting website discovery."""

    attempts: tuple[AttemptOutcome, ...]
    awaiting_window: bool
    duplicate: bool = False


def _keys(client: "S3Client", bucket: str, prefix: str) -> set[str]:
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    return {item["Key"] for page in pages for item in page.get("Contents", [])}


def _window(client: "S3Client", bucket: str, tick: ScheduledPoll, clock: Callable[[], datetime],
            invocation_id: UUID) -> EpexWindow:
    prefix = f"market-data/polls/epex/{tick.auction_day}/"
    pinned = prefix + "window.json"
    if pinned in _keys(client, bucket, pinned):
        with client.get_object(Bucket=bucket, Key=pinned)["Body"] as stream:
            window = EpexWindow.model_validate_json(stream.read())
        if window.date_window[-1] != tick.days()[0]:
            raise ValueError(f"Incorrect pinned dates at {pinned}")
        return window

    attempt = uuid4()
    check_ready(client, bucket, "epex", clock(), invocation_id)
    try:
        response = urlopen(discovery_request(), timeout=30)
    except HTTPError as error:
        response = error
    with response:
        status = int(response.status)
        save_retry_after(client, bucket, "epex", attempt, status=status,
                         retry_after=response.headers.get("Retry-After"), observed_at=clock(), invocation_id=invocation_id)
        body = response.read()
    key = f"{prefix}discovery/{attempt}.html"
    put_once(client, bucket, key, body, metadata={"status": str(status)})
    if status != 200:
        raise RuntimeError(f"EPEX discovery for {tick.auction_day}: HTTP {status}, attempt {attempt}")
    try:
        window = parse_window(body)
    except ValueError as error:
        raise ValueError(f"EPEX discovery for {tick.auction_day} at {key}: {error}") from error
    if window.date_window[-1] == tick.days()[0]:
        expired = tick.possible_days()[-1]
        previous = _prefix(tick, expired)
        prior_keys = _keys(client, bucket, previous)
        prior_window = f"market-data/polls/epex/{tick.refresh(expired).date()}/window.json"
        if prior_keys or prior_window in _keys(client, bucket, prior_window):
            missing = tuple(z for z in window.zones if previous + z not in prior_keys)
            if missing:
                gap = CoverageGap(delivery_day=expired, zones=missing, reason="window expired", attempt=None)
                put_once(client, bucket, previous + "expired.json", gap.model_dump_json().encode())
        put_once(client, bucket, pinned, window.model_dump_json().encode())
    return window


def _claim(client: "S3Client", bucket: str, tick: ScheduledPoll, invocation_id: UUID) -> bool:
    """One Scheduler delivery owns a slot. Lambda retries retain their request ID."""
    minute = tick.scheduled_at.astimezone(UTC).replace(second=0, microsecond=0)
    key = f"market-data/polls/{tick.publisher}/slots/{minute.isoformat()}"
    return select_once(client, bucket, key, invocation_id) == invocation_id


def scheduled_collection(client: "S3Client", bucket: str, tick: ScheduledPoll, invocation_id: UUID,
                         *, clock: Callable[[], datetime] = lambda: datetime.now(tz=UTC)) -> PassResult:
    """Retry outstanding scopes, leaving completed editions untouched until their next refresh."""
    if not _claim(client, bucket, tick, invocation_id):
        return PassResult(attempts=(), awaiting_window=False, duplicate=True)
    days = tick.days()
    zones = publisher_scopes(tick.publisher)
    awaiting = False
    if tick.publisher == "epex":
        window = _window(client, bucket, tick, clock, invocation_id)
        awaiting = window.date_window[-1] != days[0]
        if not set(window.date_window) <= set(tick.possible_days()):
            raise ValueError(f"Unexpected EPEX dates for {tick.auction_day}: {window.date_window}")
        days = tuple(reversed(window.date_window))
        zones = window.zones

    results: list[AttemptOutcome] = []
    for day in days:
        prefix = _prefix(tick, day)
        complete = _keys(client, bucket, _delivery(tick, day))
        selection = prefix + "selected/"
        polls = []
        for zone in zones:
            if prefix + zone in complete:
                continue
            poll = Poll(attempt_id=uuid4(), publisher=tick.publisher, dataset=publisher_dataset(tick.publisher),
                        delivery_day=day, zone=zone)
            if selection + zone in complete:
                with client.get_object(Bucket=bucket, Key=selection + zone)["Body"] as stream:
                    selected = UUID(stream.read().decode())
                resume_edition(client, bucket, poll.model_copy(update={"attempt_id": selected}))
                put_once(client, bucket, prefix + zone, str(selected).encode())
            else:
                polls.append(poll)
        if not polls:
            continue

        def checkpoint(outcome: AttemptOutcome) -> None:
            if outcome.outcome == "validated":
                put_once(client, bucket, prefix + outcome.zone, str(outcome.selected_attempt_id or outcome.attempt_id).encode())

        attempts = collect_polls(client, bucket, polls, clock, invocation_id,
                                 deadline=tick.deadline(day), covered=_covered(tick, day, complete),
                                 selection=selection, checkpoint=checkpoint)
        results.extend(attempts)
        if len(attempts) < len(polls) or attempts[-1].publisher_retry_at is not None:
            break
    return PassResult(attempts=tuple(results), awaiting_window=awaiting)
