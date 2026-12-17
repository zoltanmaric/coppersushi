"""Immutable writes shared by pipeline storage adapters."""
from typing import TYPE_CHECKING, TypedDict
from uuid import UUID

from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class ConditionalWrite(TypedDict, total=False):
    """S3 precondition for creating a missing key or replacing its observed version."""
    IfMatch: str
    IfNoneMatch: str


def write_condition(etag: str | None) -> ConditionalWrite:
    if etag is None:
        return {"IfNoneMatch": "*"}
    return {"IfMatch": etag}


def select_once(client: "S3Client", bucket: str, key: str, candidate: UUID) -> UUID:
    """Return the first ID stored at this key, including after a concurrent write."""
    try:
        client.put_object(Bucket=bucket, Key=key, Body=str(candidate).encode(), IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        with client.get_object(Bucket=bucket, Key=key)["Body"] as stream:
            return UUID(stream.read().decode())
    return candidate


def put_once(client: "S3Client", bucket: str, key: str, body: bytes, *, metadata: dict[str, str] | None = None) -> None:
    """Create an immutable object, accepting retries with identical bytes and metadata."""
    try:
        client.put_object(Bucket=bucket, Key=key, Body=body, Metadata=metadata or {}, IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        existing = client.get_object(Bucket=bucket, Key=key)
        with existing["Body"] as stream:
            if existing.get("Metadata", {}) != (metadata or {}) or stream.read() != body:
                raise ValueError(f"Immutable S3 key has different content: {key}") from error
