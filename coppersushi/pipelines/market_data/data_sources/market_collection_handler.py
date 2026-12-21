"""One independent market publisher poll, invoked by Scheduler or a researcher."""
from datetime import date, timedelta
from http.client import HTTPException
import os
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, get_args
from uuid import UUID

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from coppersushi.pipelines.market_data.data_sources.entsoe_auction_prices import is_gateway_connect_timeout
from coppersushi.pipelines.market_data.data_sources.responses import read_invocation_failures, read_response, record_timeout_only_execution
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, AuctionZone, MarketZone, Publisher
from coppersushi.pipelines.market_day import MarketDay
from coppersushi.pipelines.market_data.polling import MarketScope, ScheduledPoll, publisher_scopes
from coppersushi.pipelines.market_data.data_sources.scheduled_collection import overdue, poll_cooldowns, scheduled_collection
from coppersushi.pipelines.market_data.data_sources.collect_market_editions import collect_day
from coppersushi.pipelines.market_data.data_sources.publisher_cooldown import PublisherCoolingDown


if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


FAILURE_ATTEMPTS_PREFIX = "Market poll failed attempts: "


class PublisherReadTimeoutOnly(RuntimeError):
    """Verified upstream timeouts. EventBridge matches this exception name."""

    def __init__(self, details: str, failures: list[AttemptOutcome]) -> None:
        super().__init__(details)
        self.failures = failures


class PollRequest(BaseModel):
    """A fixed delivery day or an offset from the scheduled Berlin date."""

    model_config = ConfigDict(extra="forbid")

    publisher: Publisher
    zones: tuple[MarketZone, ...] | None = None
    delivery_day: date | None = None
    scheduled_at: AwareDatetime | None = None
    day_offset: Literal[0, 1] | None = None

    @model_validator(mode="after")
    def check_day(self) -> "PollRequest":
        if self.zones is not None:
            if not self.zones or len(set(self.zones)) != len(self.zones):
                raise ValueError("Requested zone list must be nonempty and unique")
            if self.publisher == "smard" and self.zones != ("DE-LU",):
                raise ValueError("SMARD only supplies DE-LU")
            if self.publisher != "jao" and not set(self.zones) <= set(publisher_scopes(self.publisher)):
                raise ValueError(f"Unknown zone for {self.publisher}")
        if self.delivery_day is None:
            if self.scheduled_at is None or self.day_offset is None:
                raise ValueError("Scheduled collection needs a timestamp and delivery-day offset")
        elif self.scheduled_at is not None or self.day_offset is not None:
            raise ValueError("Choose a fixed delivery day or a scheduled poll")
        return self

    def auction_zones(self) -> tuple[MarketZone, ...]:
        """Resolve the default bidding zones for price polls."""
        if self.publisher == "jao":
            return get_args(AuctionZone)
        return self.zones or tuple(zone for zone in publisher_scopes(self.publisher) if zone != "CORE")

    def scopes(self) -> tuple[MarketScope, ...]:
        """Resolve the affected archive scopes a collector can write."""
        return ("CORE",) if self.publisher == "jao" else self.auction_zones()

    def day(self) -> date:
        """Resolve the delivery date in the market timezone."""
        if self.delivery_day is not None:
            return self.delivery_day
        assert self.scheduled_at is not None and self.day_offset is not None
        return MarketDay.containing(self.scheduled_at).date + timedelta(days=self.day_offset)


class _Invocation(Protocol):
    aws_request_id: str


def handler(event: dict, context: _Invocation) -> dict:
    """Store every zone attempt before surfacing publisher failures to Lambda."""
    request = TypeAdapter(ScheduledPoll | PollRequest).validate_python(event)
    client = boto3.client("s3")
    bucket = os.environ["COPPERSUSHI_CACHE_BUCKET"]
    invocation_id = UUID(context.aws_request_id)
    try:
        if isinstance(request, ScheduledPoll):
            return _scheduled(client, bucket, request, invocation_id)
        return _poll(client, bucket, request, request.day(), request.auction_zones(), invocation_id)
    except PublisherReadTimeoutOnly as error:
        # A previous execution may have died before it could archive its cause.
        # Suppression requires positive evidence for the entire retry budget.
        try:
            executions = record_timeout_only_execution(client, bucket, invocation_id, error.failures)
        except (BotoCoreError, ClientError, OSError, HTTPException, ValueError) as archive_error:
            raise RuntimeError(f"{error}. Cannot record timeout evidence for {invocation_id}: {archive_error}") from archive_error
        expected = TypeAdapter(Annotated[int, Field(ge=1, le=3)]).validate_python(
            os.environ["COPPERSUSHI_MARKET_ASYNC_ATTEMPTS"]
        )
        if executions != expected:
            raise RuntimeError(f"{error}. Verified timeout-only executions: {executions}/{expected}. "
                               f"Check Lambda logs for request {invocation_id} for executions without a marker.") from None
        raise


def _scheduled(client: "S3Client", bucket: str, tick: ScheduledPoll, invocation_id: UUID) -> dict:
    try:
        result = scheduled_collection(client, bucket, tick, invocation_id)
    except PublisherCoolingDown as pause:
        expected = poll_cooldowns(client, bucket, tick, pause.invocation_attempts)
        previous = read_invocation_failures(client, bucket, tick.possible_days(), invocation_id, expected)
        overdue(client, bucket, tick, cooldown=pause.attempt, failures=tuple(a.attempt_id for a in previous))
        _raise_failures(client, bucket, previous)
        return {"publisher": tick.publisher, "status": "deferred", "retry_at": pause.until.isoformat(),
                "attempt_id": str(pause.attempt)}
    if result.duplicate:
        return {"publisher": tick.publisher, "status": "duplicate"}
    failures = [a for a in result.attempts if a.outcome == "failed" and a.publisher_retry_at is None]
    throttle = next((a.attempt_id for a in result.attempts if a.publisher_retry_at is not None), None)
    if throttle or result.awaiting_window:
        overdue(client, bucket, tick, cooldown=throttle, awaiting=result.awaiting_window,
                failures=tuple(a.attempt_id for a in failures))
    if failures:
        ids = {a.attempt_id for a in failures}
        earlier = [a for a in read_invocation_failures(client, bucket, tick.possible_days(), invocation_id)
                   if a.attempt_id not in ids]
        _raise_failures(client, bucket, failures, earlier)
    pending = result.awaiting_window or any(a.outcome != "validated" for a in result.attempts)
    return {"publisher": tick.publisher, "status": "pending" if pending else "complete",
            "attempt_ids": [str(a.attempt_id) for a in result.attempts],
            "edition_attempt_ids": [str(a.selected_attempt_id or a.attempt_id) for a in result.attempts
                                    if a.outcome == "validated"]}


def _poll(client: "S3Client", bucket: str, request: PollRequest, day: date,
          zones: tuple[MarketZone, ...], invocation_id: UUID) -> dict:
    try:
        attempts = collect_day(client, bucket, request.publisher, day, zones=zones, invocation_id=invocation_id)
    except PublisherCoolingDown as active:
        previous = read_invocation_failures(client, bucket, day, invocation_id, active.invocation_attempts)
        return _deferred(client, bucket, request, day, active, previous)
    failures = [attempt for attempt in attempts if attempt.outcome == "failed"]
    actionable = [failure for failure in failures if failure.publisher_retry_at is None]
    recovered = {attempt.zone for attempt in attempts if attempt.outcome != "failed"}
    if actionable:
        earlier = []
        if request.publisher in {"entsoe", "jao"}:
            seen = {failure.attempt_id for failure in actionable}
            try:
                prior = read_invocation_failures(client, bucket, day, invocation_id)
            except (BotoCoreError, ClientError, OSError, HTTPException, ValueError) as error:
                raise RuntimeError(f"{_current_failure_message(actionable)}. "
                                   f"Cannot read earlier attempts for {invocation_id}: {error}") from error
            earlier = [failure for failure in prior if failure.attempt_id not in seen]
        _raise_failures(client, bucket, actionable, earlier)
    if failures:
        throttle = failures[-1]
        assert throttle.publisher_retry_at is not None
        pause = PublisherCoolingDown(request.publisher, throttle.publisher_retry_at, throttle.attempt_id)
        previous = read_invocation_failures(client, bucket, day, invocation_id)
        outstanding = [failure for failure in previous if failure.zone not in recovered]
        resolved = [failure for failure in previous if failure.zone in recovered]
        return _deferred(client, bucket, request, day, pause, outstanding, resolved)
    result = {"publisher": request.publisher, "delivery_day": day.isoformat(),
              "attempt_ids": [str(attempt.attempt_id) for attempt in attempts]}
    if any(attempt.outcome == "pending" for attempt in attempts):
        result["status"] = "pending"
    return result


def _deferred(client: "S3Client", bucket: str, request: PollRequest, day: date,
              pause: PublisherCoolingDown, failures: list[AttemptOutcome],
              earlier: list[AttemptOutcome] | None = None) -> dict:
    _raise_failures(client, bucket, failures, earlier)
    return {"publisher": request.publisher, "delivery_day": day.isoformat(),
            "status": "deferred", "retry_at": pause.until.isoformat(), "attempt_id": str(pause.attempt)}


def _eligible_timeout(client: "S3Client", bucket: str, failure: AttemptOutcome) -> bool:
    if failure.transport_failure == "upstream_read_timeout":
        return failure.publisher in {"entsoe", "jao"}
    if failure.publisher != "entsoe" or not (failure.diagnostic or "").startswith("HTTP 599:"):
        return False
    # The diagnostic contains at most 512 bytes. Verify all errors in the original response.
    response = read_response(client, bucket, failure.attempt_id)
    return (response.receipt.publisher == failure.publisher and response.receipt.zone == failure.zone
            and response.receipt.delivery_day == failure.delivery_day and response.receipt.http_status == 599
            and is_gateway_connect_timeout(response.body))


def _failure_details(failures: list[AttemptOutcome]) -> str:
    return "; ".join(f"{f.publisher} {f.delivery_day} {f.zone} attempt {f.attempt_id}: {f.diagnostic}"
                     for f in failures)


def _current_failure_message(failures: list[AttemptOutcome],
                             earlier: list[AttemptOutcome] | None = None) -> str:
    ids = ",".join(str(failure.attempt_id) for failure in failures + (earlier or []))
    return f"{FAILURE_ATTEMPTS_PREFIX}{ids}\nFailed market polls: {_failure_details(failures)}"


def _raise_failures(client: "S3Client", bucket: str, failures: list[AttemptOutcome],
                    earlier: list[AttemptOutcome] | None = None) -> None:
    if failures:
        message = _current_failure_message(failures, earlier)
        if earlier:
            message += f". Earlier attempts: {_failure_details(earlier)}"
        evidence = failures + (earlier or [])
        try:
            timeout_only = all(_eligible_timeout(client, bucket, f) for f in evidence)
        except (BotoCoreError, ClientError, OSError, HTTPException, ValueError) as error:
            raise RuntimeError(f"{message}. Cannot verify timeout evidence: {error}") from error
        if timeout_only:
            raise PublisherReadTimeoutOnly(message, evidence)
        raise RuntimeError(message)
