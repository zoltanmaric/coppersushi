"""Resume publisher polls from immutable daily windows and per-scope archive checkpoints."""
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import UUID, uuid4

from botocore.exceptions import ClientError
from pydantic import BaseModel

from coppersushi.pipelines.data_sources.s3 import put_once
from coppersushi.pipelines.market_data.data_sources.collect_market_editions import collect_polls
from coppersushi.pipelines.market_data.data_sources.epex_auction_curves import EpexWindow, discovery_request, parse_window
from coppersushi.pipelines.market_data.data_sources.publisher_cooldown import check_ready, save_retry_after
from coppersushi.pipelines.market_data.polling import ScheduledPoll, publisher_scopes
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, Poll, publisher_dataset

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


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
        put_once(client, bucket, pinned, window.model_dump_json().encode())
    return window


def _claim(client: "S3Client", bucket: str, tick: ScheduledPoll, invocation_id: UUID) -> bool:
    """One Scheduler delivery owns a slot. Lambda retries retain their request ID."""
    minute = tick.scheduled_at.astimezone(UTC).replace(second=0, microsecond=0)
    key = f"market-data/polls/{tick.publisher}/slots/{minute.isoformat()}"
    owner = str(invocation_id).encode()
    try:
        client.put_object(Bucket=bucket, Key=key, Body=owner, IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        with client.get_object(Bucket=bucket, Key=key)["Body"] as stream:
            return stream.read() == owner
    return True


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
        days = tuple(day for day in days if day in window.date_window)
        zones = window.zones

    results: list[AttemptOutcome] = []
    for day in days:
        prefix = f"market-data/polls/{tick.publisher}/{tick.refresh(day).isoformat()}/{day}/"
        complete = _keys(client, bucket, prefix)
        polls = [Poll(attempt_id=uuid4(), publisher=tick.publisher, dataset=publisher_dataset(tick.publisher),
                      delivery_day=day, zone=zone) for zone in zones if prefix + zone not in complete]
        if not polls:
            continue

        def checkpoint(outcome: AttemptOutcome) -> None:
            if outcome.outcome == "validated":
                put_once(client, bucket, prefix + outcome.zone, str(outcome.attempt_id).encode())

        attempts = collect_polls(client, bucket, polls, clock, invocation_id,
                                 deadline=tick.deadline(day), checkpoint=checkpoint)
        results.extend(attempts)
        if len(attempts) < len(polls) or attempts[-1].publisher_retry_at is not None:
            break
    return PassResult(attempts=tuple(results), awaiting_window=awaiting)
