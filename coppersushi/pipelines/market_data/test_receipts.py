from datetime import UTC, date, datetime
from hashlib import sha256
from io import BytesIO
import json
from uuid import uuid4
from typing import Any

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from mypy_boto3_s3 import S3Client

from coppersushi.pipelines.market_data.data_sources.responses import (
    NoResponseBody, read_attempt, read_response, save_failure, save_response,
)
from coppersushi.pipelines.market_data.response_models import FailedAttempt, Poll


class MemoryS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, str]] = {}
        self.interrupt_receipt = True

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, IfNoneMatch: str | None, Metadata: dict[str, str] | None = None) -> None:
        assert IfNoneMatch == "*"
        if self.interrupt_receipt and "/attempts/" in Key:
            self.interrupt_receipt = False
            raise TimeoutError("interrupted before receipt")
        if Key in self.objects:
            raise ClientError({"Error": {"Code": "PreconditionFailed"},
                               "ResponseMetadata": {"HTTPStatusCode": 412, "HTTPHeaders": {},
                                                    "HostId": "", "RequestId": "", "RetryAttempts": 0}}, "PutObject")
        self.objects[Key] = Body
        self.metadata[Key] = Metadata or {}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": BytesIO(self.objects[Key]), **self.head_object(Bucket=Bucket, Key=Key)}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Metadata": self.metadata[Key]}


@pytest.mark.parametrize(("http_status", "body"), [(200, b""), (503, b"maintenance"), (599, b"\xff")])
def test_read_archived_http_response(http_status: int, body: bytes, s3_client: S3Client) -> None:
    store = s3_client
    poll = Poll(attempt_id=uuid4(), publisher="entsoe", dataset="day_ahead_auction_prices",
                zone="DE-LU", delivery_day=date(2026, 11, 20))
    receipt = save_response(store, "test-bucket", poll, body, received_at=datetime.now(UTC), http_status=http_status)
    archived = read_response(store, "test-bucket", poll.attempt_id)
    assert archived.receipt == receipt
    assert archived.body == body
    key = f"market-data/attempts/{poll.attempt_id}"
    metadata = store.head_object(Bucket="test-bucket", Key=key)["Metadata"]
    store.put_object(Bucket="test-bucket", Key=key, Body=b"corrupted object", Metadata=metadata)
    with pytest.raises(ValueError, match="checksum mismatch"):
        read_response(store, "test-bucket", poll.attempt_id)
    wrong_id = uuid4()
    wrong_key = key.replace(str(poll.attempt_id), str(wrong_id))
    store.put_object(Bucket="test-bucket", Key=wrong_key, Body=body, Metadata=metadata)
    with pytest.raises(ValueError, match="identity differs"):
        read_response(store, "test-bucket", wrong_id)


def test_interrupted_poll_retry_and_independent_receipts(s3_client: S3Client) -> None:
    store = s3_client
    poll = Poll(attempt_id=uuid4(), publisher="entsoe", dataset="day_ahead_auction_prices",
                zone="DE-LU", delivery_day=date(2026, 11, 20))
    body = b"example provider response"
    now = datetime.now(UTC)
    with Stubber(store) as stub:
        stub.add_client_error("put_object", service_error_code="ServiceUnavailable", http_status_code=503)
        with pytest.raises(ClientError, match="ServiceUnavailable"):
            save_response(store, "test-bucket", poll, body, received_at=now, http_status=200)
        stub.assert_no_pending_responses()
    assert store.list_objects_v2(Bucket="test-bucket").get("KeyCount") == 0
    with pytest.raises(ClientError) as missing_object:
        read_attempt(store, "test-bucket", poll.attempt_id)
    assert missing_object.value.response["ResponseMetadata"]["HTTPStatusCode"] == 404
    receipt = save_response(store, "test-bucket", poll, body, received_at=now, http_status=200)
    assert receipt.body_sha256 == sha256(body).hexdigest()
    save_response(store, "test-bucket", poll, body, received_at=now, http_status=200)
    second_poll = poll.model_copy(update={"attempt_id": uuid4()})
    second = save_response(store, "test-bucket", second_poll, body, received_at=now, http_status=200)
    assert store.list_objects_v2(Bucket="test-bucket")["KeyCount"] == 2
    assert read_attempt(store, "test-bucket", second.attempt_id) == second
    failed = FailedAttempt(**poll.model_dump(), kind="failure", completed_at=now, reason="timed out")
    with pytest.raises(ValueError, match="different content"):
        save_failure(store, "test-bucket", failed)
    assert read_attempt(store, "test-bucket", poll.attempt_id) == receipt
    with pytest.raises(ValueError, match="different content"):
        save_response(store, "test-bucket", poll, body, received_at=now, http_status=503)
    failure = failed.model_copy(update={"attempt_id": uuid4(), "reason": "é" * 3000})
    save_failure(store, "test-bucket", failure)
    assert read_attempt(store, "test-bucket", failure.attempt_id) == failure
    with pytest.raises(NoResponseBody) as missing:
        read_response(store, "test-bucket", failure.attempt_id)
    assert missing.value.failure == failure
    assert failure.reason in str(missing.value)


def test_retry_preserves_receipt_written_before_optional_http_metadata(s3_client: S3Client) -> None:
    store = s3_client
    poll = Poll(attempt_id=uuid4(), publisher="entsoe", dataset="day_ahead_auction_prices",
                zone="DE-LU", delivery_day=date(2026, 11, 20))
    body = b"original response"
    now = datetime(2026, 11, 19, 12, tzinfo=UTC)
    fields = {
        **poll.model_dump(mode="json"), "kind": "response", "received_at": "2026-11-19T12:00:00Z",
        "http_status": 200, "body_sha256": sha256(body).hexdigest(),
    }
    key = f"market-data/attempts/{poll.attempt_id}"
    metadata = {"receipt": json.dumps(fields, ensure_ascii=True, sort_keys=True, separators=(",", ":"))}
    store.put_object(Bucket="test-bucket", Key=key, Body=body, Metadata=metadata, IfNoneMatch="*")

    receipt = save_response(store, "test-bucket", poll, body, received_at=now, http_status=200)
    assert read_attempt(store, "test-bucket", poll.attempt_id) == receipt
    assert store.head_object(Bucket="test-bucket", Key=key)["Metadata"] == metadata


def test_oversize_response_metadata_identifies_field_before_writing(s3_client: S3Client) -> None:
    body = b"upstream error"
    poll = Poll(attempt_id=uuid4(), publisher="entsoe", dataset="day_ahead_auction_prices",
                zone="DE-LU", delivery_day=date(2026, 11, 20))
    with pytest.raises(ValueError, match=r"limit is 2048. Largest field: headers.X-Request-ID"):
        save_response(s3_client, "test-bucket", poll, body, received_at=datetime.now(UTC), http_status=503,
                      headers={"X-Request-ID": "x" * 2048})
    assert s3_client.list_objects_v2(Bucket="test-bucket").get("KeyCount") == 0
