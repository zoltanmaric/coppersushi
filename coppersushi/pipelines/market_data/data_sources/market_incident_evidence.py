"""Read durable failure and recovery evidence for market collector incidents."""
from datetime import date
from http.client import HTTPException
import logging
import re
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from coppersushi.pipelines.market_data.data_sources.editions import read_edition
from coppersushi.pipelines.market_data.data_sources.market_collection_handler import FAILURE_ATTEMPTS_PREFIX, PollRequest
from coppersushi.pipelines.market_data.data_sources.responses import read_invocation_failures
from coppersushi.pipelines.market_data.data_sources.scheduled_collection import CoverageOverdue, CoverageReport
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, Publisher
from coppersushi.pipelines.market_data.polling import MarketScope, ScheduledPoll, publisher_scopes
from coppersushi.pipelines.market_day import MarketDay

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_LOG = logging.getLogger(__name__)



class MarketEvidence(BaseModel):
    """One failed poll or complete archived edition for a delivery scope."""

    model_config = ConfigDict(frozen=True)
    publisher: Publisher
    delivery_day: date
    zone: MarketScope
    observed_at: AwareDatetime
    kind: Literal["failure", "complete"]
    evidence_id: str
    diagnostic: str | None = None


class _BoundaryModel(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class _RequestContext(_BoundaryModel):
    request_id: UUID = Field(alias="requestId")
    function_arn: str = Field(alias="functionArn")
    condition: str | None = None
    attempts: Annotated[int, Field(ge=0)] | None = Field(default=None, alias="approximateInvokeCount")


class _ResponsePayload(_BoundaryModel):
    error_type: str | None = Field(default=None, alias="errorType")
    error_message: str | None = Field(default=None, alias="errorMessage")


class _InvocationRecord(_BoundaryModel):
    timestamp: AwareDatetime
    context: _RequestContext = Field(alias="requestContext")
    request: ScheduledPoll | PollRequest = Field(alias="requestPayload")
    payload: _ResponsePayload | None = Field(default=None, alias="responsePayload")


class _FailureEvent(_BoundaryModel):
    resources: list[str]
    detail: _InvocationRecord


class _Bucket(_BoundaryModel):
    name: str


class _Object(_BoundaryModel):
    key: str
    etag: str
    version_id: str | None = Field(default=None, alias="version-id")


class _ObjectCreated(_BoundaryModel):
    bucket: _Bucket
    object: _Object


class _EditionEvent(_BoundaryModel):
    detail: _ObjectCreated


def read_evidence(client: "S3Client", bucket: str, event: dict) -> tuple[MarketEvidence, ...]:
    """Decode an AWS destination or object creation event and verify its archive evidence."""
    event_type = (event.get("source"), event.get("detail-type"))
    match event_type:
        case ("lambda", "Lambda Function Invocation Result - Failure"):
            return _failure_evidence(client, bucket, _FailureEvent.model_validate(event))
        case ("aws.s3", "Object Created"):
            return _edition_evidence(client, bucket, _EditionEvent.model_validate(event).detail)
        case _:
            raise ValueError("Unsupported market incident event")


def _failure_evidence(client: "S3Client", bucket: str, event: _FailureEvent) -> tuple[MarketEvidence, ...]:
    record = event.detail
    request, context, payload = record.request, record.context, record.payload
    function = re.fullmatch(r"arn:[^:]+:lambda:[^:]+:\d{12}:function:(?P<name>[^:]+)(?::[^:]+)?",
                            context.function_arn)
    if (function is None or function["name"] != f"coppersushi-trial-market-{request.publisher}"
            or not any(arn == context.function_arn or context.function_arn.startswith(arn + ":")
                       for arn in event.resources)):
        raise ValueError("Collector function does not match the Lambda destination event")

    if isinstance(request, ScheduledPoll):
        days = request.days()
        zones = publisher_scopes(request.publisher)
    else:
        days = (request.day(),)
        zones = request.scopes()
    missing: tuple[MarketEvidence, ...] = ()
    attempt_ids = _current_attempt_ids(payload)
    if isinstance(request, ScheduledPoll) and payload and payload.error_type == CoverageOverdue.__name__:
        report = CoverageReport.model_validate_json(payload.error_message or "")
        gaps = report.gaps
        if not gaps or any(g.delivery_day not in days or not g.zones or not set(g.zones) <= set(zones) for g in gaps):
            raise ValueError("Invalid overdue scope in collector event")
        missing = tuple(MarketEvidence(
            publisher=request.publisher, delivery_day=g.delivery_day, zone=zone, observed_at=record.timestamp,
            kind="failure", evidence_id=str(context.request_id),
            diagnostic=f"Coverage overdue: {g.reason}." + (f" Attempt {g.attempt}." if g.attempt else ""),
        ) for g in gaps for zone in g.zones)
        attempt_ids = report.failed_attempts
        if not attempt_ids:
            return missing
    if attempt_ids and isinstance(request, ScheduledPoll):
        days = request.possible_days()
    attempts, uncertainty = _archived_failures(client, bucket, record, attempt_ids, days, zones)
    condition = {
        "RetriesExhausted": "Lambda retry budget exhausted.",
        "EventAgeExceeded": "Lambda event expired.",
    }.get(context.condition or "", "Lambda reported an asynchronous failure.")
    if context.attempts is not None:
        condition += f" Lambda invocation count: {context.attempts}."
    if uncertainty:
        return tuple(MarketEvidence(
            publisher=request.publisher, delivery_day=day, zone=zone, observed_at=record.timestamp,
            kind="failure", evidence_id=str(context.request_id),
            diagnostic=f"{condition} {uncertainty} Affected scopes are uncertain. Showing the full request scope.",
        ) for day in days for zone in zones)
    failed = {(a.delivery_day, a.zone) for a in attempts}
    return tuple(g for g in missing if (g.delivery_day, g.zone) not in failed) + tuple(MarketEvidence(
        publisher=attempt.publisher, delivery_day=attempt.delivery_day, zone=attempt.zone, observed_at=attempt.completed_at,
        kind="failure", evidence_id=str(context.request_id),
        diagnostic=f"{condition} Attempt {attempt.attempt_id}. {_failure_summary(attempt)}",
    ) for attempt in attempts)


def _current_attempt_ids(payload: _ResponsePayload | None) -> tuple[UUID, ...]:
    # The collector writes this machine-readable line before any provider text.
    if payload is None or payload.error_type != "RuntimeError" or payload.error_message is None:
        return ()
    line, separator, _ = payload.error_message.partition("\n")
    if not separator or not line.startswith(FAILURE_ATTEMPTS_PREFIX):
        return ()
    try:
        return tuple(UUID(value) for value in line.removeprefix(FAILURE_ATTEMPTS_PREFIX).split(","))
    except ValueError:
        return ()


def _archived_failures(client: "S3Client", bucket: str, record: _InvocationRecord, ids: tuple[UUID, ...],
                       days: tuple[date, ...], zones: tuple[MarketScope, ...]) -> tuple[list[AttemptOutcome], str | None]:
    if not ids:
        return [], "Lambda did not identify specific failed attempts."
    invocation_id = record.context.request_id
    try:
        failures = read_invocation_failures(client, bucket, days, invocation_id)
    except (BotoCoreError, ClientError, OSError, HTTPException, ValueError) as error:
        _LOG.warning("Could not read archived failures for invocation %s (%s)", invocation_id, type(error).__name__)
        return [], "The archive could not verify the failed attempts."
    matched = [failure for failure in failures if failure.attempt_id in ids]
    if (len({failure.attempt_id for failure in matched}) != len(ids)
            or any(failure.outcome != "failed" or failure.publisher != record.request.publisher
                   or failure.zone not in zones or failure.completed_at > record.timestamp for failure in matched)):
        return [], "The archived attempt details did not match the failed invocation."
    # During a cooldown, the final error can identify multiple earlier failures
    # for the same zone. Emit only its latest archived failure.
    latest = {(failure.delivery_day, failure.zone): failure for failure in matched}
    return list(latest.values()), None


def _failure_summary(attempt: AttemptOutcome) -> str:
    if attempt.transport_failure == "upstream_read_timeout":
        return "The publisher response timed out."
    diagnostic = attempt.diagnostic or ""
    if status := re.match(r"HTTP ([1-5]\d\d):", diagnostic):
        return f"The publisher returned HTTP {status[1]}."
    if missing := re.match(r"SMARD prices overdue: missing (\d{1,3}) intervals ", diagnostic):
        return f"SMARD missed its publication deadline with {missing[1]} delivery intervals missing."
    if diagnostic == "No aggregated curves published":
        return "EPEX returned no aggregated curves."
    if diagnostic.startswith("Incomplete edition:") or diagnostic == "Publisher returned no observations":
        return "The publisher missed the delivery coverage deadline."
    if diagnostic.startswith("parse_response:"):
        return "The publisher response failed validation."
    if diagnostic.startswith("publish_edition:"):
        return "The edition could not be published."
    return "See the private archive for the attempt diagnostic."


def _edition_evidence(client: "S3Client", bucket: str, detail: _ObjectCreated) -> tuple[MarketEvidence, ...]:
    if detail.bucket.name != bucket:
        raise ValueError("Edition event bucket does not match the market archive")
    edition, rows = read_edition(client, bucket, detail.object.key, etag=detail.object.etag,
                                 version_id=detail.object.version_id)
    receipt = edition.receipt
    expected = set(MarketDay.on(receipt.delivery_day).market_time_units())
    # The JAO edition's union of spread intervals proves dataset availability.
    # Consumers still verify the borders and anchors needed for their own prices.
    intervals = (set(rows["curve_points"]["interval"].unique().to_list()) if isinstance(rows, dict)
                 else {row.interval for row in rows})
    if intervals != expected:
        return ()
    # S3 timestamps are rounded to the second. Use the start of that second (or
    # the exact receipt time if later) so an older edition cannot falsely recover
    # a newer failure during the same second.
    return (MarketEvidence(
        publisher=receipt.publisher, delivery_day=receipt.delivery_day, zone=receipt.zone,
        observed_at=max(receipt.received_at, edition.published_at), kind="complete",
        evidence_id=str(receipt.attempt_id), diagnostic=f"Archived {len(expected)} delivery intervals.",
    ),)
