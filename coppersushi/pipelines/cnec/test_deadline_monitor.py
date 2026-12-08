from pytest import MonkeyPatch
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from uuid import uuid4
from typing import cast
from zoneinfo import ZoneInfo
from unittest.mock import Mock

from botocore.exceptions import ClientError
from mypy_boto3_s3 import S3Client
import pytest

from coppersushi.pipelines.cnec.data_sources import deadline_monitor as monitor
from coppersushi.pipelines.cnec.data_sources.publication_evidence import FirstPublication
from coppersushi.pipelines.cnec.job import PublicationDeadline

DAY = date(2026, 12, 3)
CLOCK = PublicationDeadline(hour=20, minute=50, timezone=ZoneInfo("Europe/Brussels"))
CUTOFF = datetime(2026, 12, 2, 19, 50, tzinfo=UTC)


class Bucket:
    @property
    def client(self) -> S3Client:
        # The checkpoint fake models only the conditional object operations used here.
        return cast(S3Client, self)

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.write_fails = False

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, BytesIO | str]:
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": BytesIO(self.objects[Key]), "ETag": self.etag(Key)}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, IfMatch: str | None = None, IfNoneMatch: str | None = None) -> dict[str, str]:
        if self.write_fails and Key == monitor._CHECKPOINT:
            raise TimeoutError("checkpoint write")
        if (IfNoneMatch == "*" and Key in self.objects) or (IfMatch and IfMatch != self.etag(Key)):
            raise ClientError({"Error": {"Code": "PreconditionFailed"},
                               "ResponseMetadata": {"HTTPStatusCode": 412, "HTTPHeaders": {},
                                                    "HostId": "", "RequestId": "", "RetryAttempts": 0}}, "PutObject")
        assert IfNoneMatch == "*" or IfMatch == self.etag(Key)
        self.objects[Key] = Body
        return {"ETag": self.etag(Key)}

    def etag(self, key: str) -> str:
        return sha256(self.objects[key]).hexdigest()

    def delete_object(self, *, Bucket: str, Key: str, IfMatch: str | None) -> None:
        assert self.etag(Key) == IfMatch
        del self.objects[Key]


def first(day: date, stamp: datetime) -> FirstPublication:
    return FirstPublication(day=day, generation="a" * 24, published_at=stamp)


def test_open_days_survive_rollover_and_unknown_read_until_recovery(monkeypatch: MonkeyPatch) -> None:
    s3, metrics = Bucket(), Mock()
    manifests: dict[date, FirstPublication] = {}
    monkeypatch.setattr(monitor, "first_publication", lambda client, bucket, day: manifests.get(day))
    def tick(now: datetime) -> monitor.Checkpoint:
        return monitor.check(s3.client, metrics, "cache", DAY, CLOCK, now)
    assert tick(CUTOFF - timedelta(seconds=1)).missing == ()
    assert tick(CUTOFF).missing == (DAY,)
    assert tick(CUTOFF + timedelta(hours=5)).missing == (DAY,)
    next_day = DAY + timedelta(days=1)
    assert tick(CUTOFF + timedelta(days=1)).missing == (DAY, next_day)
    manifests[next_day] = first(next_day, CUTOFF + timedelta(days=1, minutes=2))
    assert tick(CUTOFF + timedelta(days=1, minutes=5)).missing == (DAY,)
    emitted = metrics.call_count
    with monkeypatch.context() as patch:
        patch.setattr(monitor, "first_publication", Mock(side_effect=PermissionError("read denied")))
        with pytest.raises(PermissionError, match="read denied"):
            tick(CUTOFF + timedelta(days=1, minutes=10))
        assert metrics.call_count == emitted
    manifests[DAY] = first(DAY, CUTOFF + timedelta(days=1, minutes=11))
    assert tick(CUTOFF + timedelta(days=1, minutes=15)).missing == ()
    values = [call.args[0] for call in metrics.call_args_list]
    assert values == [0, 1, 1, 2, 1, 0]
    for day in (DAY, next_day):
        for state in ("recovered", "missing"):
            key = f"{monitor._PREFIX}/{day}/{state}.json"
            assert monitor.DeadlineFinding.model_validate_json(s3.objects[key]).day == day


def test_checkpoint_retry_keeps_first_observation_and_catches_up_late_dates(monkeypatch: MonkeyPatch) -> None:
    s3, metrics = Bucket(), Mock()
    next_day = DAY + timedelta(days=1)
    observations = {DAY: first(DAY, CUTOFF - timedelta(seconds=1)),
                    next_day: first(next_day, CUTOFF + timedelta(days=1))}
    monkeypatch.setattr(monitor, "first_publication", lambda client, bucket, day: observations[day])
    now = CUTOFF + timedelta(days=1, minutes=5)
    s3.write_fails = True
    with pytest.raises(TimeoutError, match="checkpoint write"):
        monitor.check(s3.client, metrics, "cache", DAY, CLOCK, now)
    metrics.assert_not_called()
    s3.write_fails = False
    result = monitor.check(s3.client, metrics, "cache", DAY, CLOCK, now + timedelta(minutes=5))
    assert result.through == next_day and result.missing == ()
    evidence = monitor.DeadlineFinding.model_validate_json(s3.objects[f"{monitor._PREFIX}/{next_day}/recovered.json"])
    assert evidence.observed_at == now and evidence.first_publication == observations[next_day]
    assert len(s3.objects) == 2  # The on-time day needs only its first publication receipt.

def test_overlapping_invocations_cannot_publish_stale_metric_and_expired_owner_is_replaced(monkeypatch: MonkeyPatch) -> None:
    s3, metrics = Bucket(), Mock()
    monkeypatch.setattr(monitor.boto3, "client", lambda service: s3 if service == "s3" else metrics)
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "cache")
    monkeypatch.setenv("FIRST_DELIVERY_DAY", str(datetime.now(UTC).date() + timedelta(days=2)))
    monkeypatch.setenv("PUBLICATION_DEADLINE", CLOCK.model_dump_json())
    now = datetime.now(UTC)
    event = {"scheduled_at": now.isoformat()}
    context = Mock(aws_request_id=str(uuid4()))
    context.get_remaining_time_in_millis.return_value = 240000
    def during_metric(**kwargs: object) -> None:
        other = Mock(aws_request_id=str(uuid4()))
        other.get_remaining_time_in_millis.return_value = 240000
        assert monitor.handler(event, other) == {"status": "check_in_progress"}

    # The first owner timed out before it could release its lease.
    expired = monitor.CheckLease(invocation=uuid4(), expires_at=now - timedelta(minutes=1))
    s3.objects[monitor._LEASE] = expired.model_dump_json().encode()
    metrics.put_metric_data.side_effect = during_metric
    result = monitor.handler(event, context)
    assert result["missing"] == [] and monitor._LEASE not in s3.objects
    metrics.put_metric_data.assert_called_once()
