"""Check the published map independently of the workflow that prepares it."""
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
import logging
import os
from typing import TYPE_CHECKING, Literal, Protocol
from uuid import UUID

import boto3
from botocore.exceptions import ClientError
from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from coppersushi.pipelines.cnec.data_sources.publication_evidence import FirstPublication, first_publication
from coppersushi.pipelines.cnec.job import PublicationDeadline
from coppersushi.pipelines.data_sources.s3 import write_condition

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_PREFIX = "market-data/decisions/cnec/deadline"
_CHECKPOINT = f"{_PREFIX}/checkpoint.json"
_LEASE = f"{_PREFIX}/active-check.json"
_DAY = timedelta(days=1)
_LOG = logging.getLogger(__name__)


class DeadlineCheck(BaseModel):
    """Scheduler dispatch identifies the tick even when delivery is delayed."""
    model_config = ConfigDict(extra="forbid")
    scheduled_at: AwareDatetime


class Checkpoint(BaseModel):
    """Every delivery day through the cursor has been examined since rollout."""
    model_config = ConfigDict(extra="forbid")
    first_day: date
    through: date
    missing: tuple[date, ...]

    @model_validator(mode="after")
    def check_range(self) -> "Checkpoint":
        if self.through < self.first_day - _DAY or self.missing != tuple(sorted(set(self.missing))):
            raise ValueError("Invalid deadline checkpoint cursor or unordered missing dates")
        if any(day < self.first_day or day > self.through for day in self.missing):
            raise ValueError("Missing date outside the evaluated delivery days")
        return self


class DeadlineFinding(BaseModel):
    """Earliest observation of an open or already recovered deadline miss."""
    day: date
    deadline: AwareDatetime
    observed_at: AwareDatetime
    state: Literal["missing", "recovered"]
    first_publication: FirstPublication | None


def _load(client: "S3Client", bucket: str, first_day: date) -> tuple[Checkpoint, str | None]:
    try:
        stored = client.get_object(Bucket=bucket, Key=_CHECKPOINT)
    except ClientError as error:
        if error.response["Error"]["Code"] != "NoSuchKey":
            raise
        return Checkpoint(first_day=first_day, through=first_day - _DAY, missing=()), None
    with stored["Body"] as stream:
        checkpoint = Checkpoint.model_validate_json(stream.read())
    if checkpoint.first_day != first_day:
        raise ValueError(f"Configured first day {first_day} differs from checkpoint {checkpoint.first_day}")
    return checkpoint, stored["ETag"]


def _record(client: "S3Client", bucket: str, finding: DeadlineFinding) -> None:
    key = f"{_PREFIX}/{finding.day}/{finding.state}.json"
    try:
        client.put_object(Bucket=bucket, Key=key, Body=finding.model_dump_json().encode(), IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        # A previous invocation already committed the earliest observation for this transition.
    _LOG.warning("publication_deadline day=%s state=%s evidence=%s", finding.day, finding.state, key)


def check(client: "S3Client", report_count: Callable[[int], None], bucket: str, first_day: date,
          policy: PublicationDeadline, now: datetime) -> Checkpoint:
    """Catch up from the last successful check and report outstanding availability gaps."""
    if now.utcoffset() is None:
        raise ValueError("The deadline check requires an aware observation time")
    previous, etag = _load(client, bucket, first_day)
    local_day = now.astimezone(policy.timezone).date()
    latest_due = local_day + _DAY if now >= policy.on(local_day) else local_day
    due = (previous.through + _DAY * n for n in range(1, (latest_due - previous.through).days + 1))
    missing = []
    for day in (*previous.missing, *due):
        deadline = policy.on(day - _DAY)
        try:
            publication = first_publication(client, bucket, day)
        except Exception:
            _LOG.exception("Unable to check delivery day %s at deadline %s", day, deadline)
            raise
        if publication is None:
            missing.append(day)
            if day not in previous.missing:
                _record(client, bucket, DeadlineFinding(day=day, deadline=deadline, observed_at=now,
                                                       state="missing", first_publication=None))
        elif publication.available_at > deadline or day in previous.missing:
            _record(client, bucket, DeadlineFinding(day=day, deadline=deadline, observed_at=now,
                                                   state="recovered", first_publication=publication))
    current = Checkpoint(first_day=first_day, through=max(previous.through, latest_due), missing=tuple(missing))
    if current != previous or etag is None:
        client.put_object(Bucket=bucket, Key=_CHECKPOINT, Body=current.model_dump_json().encode(), **write_condition(etag))
    # This metric's SampleCount is the checker heartbeat. Failed reads and failed writes emit neither.
    report_count(len(current.missing))
    return current


def _report_count(count: int) -> None:
    boto3.client("cloudwatch").put_metric_data(Namespace="CopperSushi/CriticalElements", MetricData=[
        {"MetricName": "OverdueDeliveryDays", "Value": count, "Unit": "Count"}
    ])


class Invocation(Protocol):
    aws_request_id: str

    def get_remaining_time_in_millis(self) -> int: ...


class CheckLease(BaseModel):
    """Exclusive check ownership through the invoking Lambda's remaining lifetime."""
    invocation: UUID
    expires_at: AwareDatetime


def _acquire(client: "S3Client", bucket: str, lease: CheckLease, now: datetime) -> str | None:
    try:
        stored = client.get_object(Bucket=bucket, Key=_LEASE)
    except ClientError as error:
        if error.response["Error"]["Code"] != "NoSuchKey":
            raise
        etag = None
    else:
        with stored["Body"] as stream:
            active = CheckLease.model_validate_json(stream.read())
        if active.expires_at >= now:
            return None
        etag = stored["ETag"]
    try:
        return client.put_object(Bucket=bucket, Key=_LEASE, Body=lease.model_dump_json().encode(),
                                 **write_condition(etag))["ETag"]
    except ClientError as error:
        if error.response["Error"]["Code"] in {"PreconditionFailed", "ConditionalRequestConflict"}:
            return None
        raise


def handler(event: dict, context: Invocation) -> dict:
    request = DeadlineCheck.model_validate(event)
    client = boto3.client("s3")
    bucket = os.environ["COPPERSUSHI_CACHE_BUCKET"]
    now = datetime.now(tz=UTC)
    if request.scheduled_at > now:
        raise ValueError("Deadline check cannot run before its scheduled tick")
    # Allow for clock skew after Lambda kills a crashed or timed-out owner.
    lease = CheckLease(invocation=UUID(context.aws_request_id),
                       expires_at=now + timedelta(milliseconds=context.get_remaining_time_in_millis(), minutes=1))
    etag = _acquire(client, bucket, lease, now)
    if etag is None:
        return {"status": "check_in_progress"}
    try:
        result = check(client, _report_count, bucket, date.fromisoformat(os.environ["FIRST_DELIVERY_DAY"]),
                       PublicationDeadline.model_validate_json(os.environ["PUBLICATION_DEADLINE"]), datetime.now(tz=UTC))
        return result.model_dump(mode="json")
    finally:
        client.delete_object(Bucket=bucket, Key=_LEASE, IfMatch=etag)
