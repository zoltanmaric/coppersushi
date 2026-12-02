"""One independent market publisher poll, invoked by Scheduler or a researcher."""
from datetime import date, timedelta
import os
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, get_args
from uuid import UUID

import boto3
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from coppersushi.pipelines.market_data.data_sources.responses import read_invocation_failures, record_timeout_only_execution
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, AuctionZone, Publisher
from coppersushi.pipelines.market_day import MarketDay
from coppersushi.pipelines.market_data.data_sources.collect_market_editions import collect_day
from coppersushi.pipelines.market_data.data_sources.publisher_cooldown import PublisherCoolingDown


if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class PublisherReadTimeoutOnly(RuntimeError):
    """Every outstanding failure is a verified read timeout for a monitored publisher."""

    def __init__(self, details: str, failures: list[AttemptOutcome]) -> None:
        super().__init__(details)
        self.failures = failures


class PollRequest(BaseModel):
    """A fixed delivery day or an offset from the scheduled Berlin date."""

    model_config = ConfigDict(extra="forbid")

    publisher: Publisher
    zones: tuple[AuctionZone, ...] | None = None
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
        if self.delivery_day is None:
            if self.scheduled_at is None or self.day_offset is None:
                raise ValueError("Scheduled collection needs a timestamp and delivery-day offset")
        elif self.scheduled_at is not None or self.day_offset is not None:
            raise ValueError("Choose a fixed delivery day or a scheduled poll")
        return self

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
    request = PollRequest.model_validate(event)
    day = request.day()
    zones = request.zones or (("DE-LU",) if request.publisher == "smard" else get_args(AuctionZone))
    client = boto3.client("s3")
    bucket = os.environ["COPPERSUSHI_CACHE_BUCKET"]
    invocation_id = UUID(context.aws_request_id)
    try:
        return _poll(client, bucket, request, day, zones, invocation_id)
    except PublisherReadTimeoutOnly as error:
        # A previous execution may have died before it could archive its cause.
        # Suppression requires positive evidence for the entire retry budget.
        executions = record_timeout_only_execution(client, bucket, invocation_id, error.failures)
        expected = TypeAdapter(Annotated[int, Field(ge=1, le=3)]).validate_python(
            os.environ["COPPERSUSHI_MARKET_ASYNC_ATTEMPTS"]
        )
        if executions != expected:
            raise RuntimeError(f"{error}. Verified timeout-only executions: {executions}/{expected}") from None
        raise


def _poll(client: "S3Client", bucket: str, request: PollRequest, day: date,
          zones: tuple[AuctionZone, ...], invocation_id: UUID) -> dict:
    try:
        attempts = collect_day(client, bucket, request.publisher, day, zones=zones, invocation_id=invocation_id)
    except PublisherCoolingDown as active:
        previous = read_invocation_failures(client, bucket, day, invocation_id, active.invocation_attempts)
        return _deferred(request, day, active, previous)
    failures = [attempt for attempt in attempts if attempt.outcome == "failed"]
    actionable = [failure for failure in failures if failure.publisher_retry_at is None]
    recovered = {attempt.zone for attempt in attempts if attempt.outcome != "failed"}
    if actionable:
        # A later socket timeout can otherwise hide an earlier parse failure for
        # the same zone under Lambda's original invocation ID.
        if all(_eligible_read_timeout(failure) for failure in actionable):
            prior = read_invocation_failures(client, bucket, day, invocation_id)
            seen = {failure.attempt_id for failure in actionable}
            actionable.extend(failure for failure in prior if failure.zone not in recovered and failure.attempt_id not in seen)
        _raise_failures(actionable)
    if failures:
        throttle = failures[-1]
        assert throttle.publisher_retry_at is not None
        pause = PublisherCoolingDown(request.publisher, throttle.publisher_retry_at, throttle.attempt_id)
        previous = read_invocation_failures(client, bucket, day, invocation_id)
        return _deferred(request, day, pause, [failure for failure in previous if failure.zone not in recovered])
    result = {"publisher": request.publisher, "delivery_day": day.isoformat(),
              "attempt_ids": [str(attempt.attempt_id) for attempt in attempts]}
    if any(attempt.outcome == "pending" for attempt in attempts):
        result["status"] = "pending"
    return result


def _deferred(request: PollRequest, day: date, pause: PublisherCoolingDown, failures: list[AttemptOutcome]) -> dict:
    _raise_failures(failures)
    return {"publisher": request.publisher, "delivery_day": day.isoformat(),
            "status": "deferred", "retry_at": pause.until.isoformat(), "attempt_id": str(pause.attempt)}


def _eligible_read_timeout(failure: AttemptOutcome) -> bool:
    return failure.publisher in {"entsoe", "jao"} and failure.transport_failure == "upstream_read_timeout"


def _raise_failures(failures: list[AttemptOutcome]) -> None:
    if failures:
        details = "; ".join(f"{f.publisher} {f.delivery_day} {f.zone} attempt {f.attempt_id}: {f.diagnostic}" for f in failures)
        message = f"Failed market polls: {details}"
        if all(_eligible_read_timeout(f) for f in failures):
            raise PublisherReadTimeoutOnly(message, failures)
        raise RuntimeError(message)
