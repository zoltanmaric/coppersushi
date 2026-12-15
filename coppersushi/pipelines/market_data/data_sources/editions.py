"""Publish immutable publisher editions and read every edition eligible at a cutoff."""
from collections.abc import Mapping, Sequence
from datetime import date, datetime
import re
from typing import TYPE_CHECKING
from uuid import UUID

from botocore.exceptions import ClientError
from pandera.errors import SchemaError
from polars.exceptions import PolarsError

from coppersushi.pipelines.market_data.data_sources.responses import read_attempt
from coppersushi.pipelines.market_data.data_sources.parquet import SCHEMA_VERSION, decode_receipt, decode_table, encode_table
from coppersushi.pipelines.market_data.edition_models import PriceRow, PublishedEdition, SpreadRow, object_visible_by
from coppersushi.pipelines.market_data.response_models import ResponseReceipt

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


def publish_edition(client: "S3Client", bucket: str, receipt: ResponseReceipt,
                    rows: Sequence[PriceRow | SpreadRow]) -> None:
    """Commit validated rows for an already-landed receipt in one conditional write."""
    key = _edition_key(receipt)
    data = encode_table(receipt, rows)
    try:
        client.put_object(Bucket=bucket, Key=key, Body=data, Metadata=_metadata(receipt), IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        saved_receipt, saved_rows = _read_edition(client, bucket, key)
        if saved_receipt != receipt or set(saved_rows) != set(rows):
            raise ValueError(f"Conflicting edition at {key}") from error


def read_editions(client: "S3Client", bucket: str, day: date,
                  cutoff: datetime, *, publishers: frozenset[str] | None = None,
                  discover_from_edition: bool = False) -> list[tuple[PublishedEdition, list[PriceRow | SpreadRow]]]:
    """Read all eligible editions, including validated tables with zero rows."""
    if cutoff.utcoffset() is None:
        raise ValueError("Edition discovery requires an aware cutoff")
    editions = []
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=_day_prefix(day))
    for page in pages:
        for item in page.get("Contents", []):
            key = item["Key"]
            if not key.endswith(".parquet") or object_visible_by(item["LastModified"]) > cutoff:
                continue
            if discover_from_edition:
                # The shared date prefix does not identify the publisher. Discover it
                # from the committed edition before asking for the matching raw receipt.
                data, metadata = _edition_bytes(client, bucket, key)
                try:
                    identity = decode_receipt(data)
                except (PolarsError, ValueError) as error:
                    raise ValueError(f"Invalid Parquet edition at {key} ({type(error).__name__})") from error
                if publishers is not None and identity.publisher not in publishers:
                    continue
                receipt, rows = _decode_edition(key, data, metadata)
                raw_receipt = read_attempt(client, bucket, receipt.attempt_id)
            else:
                raw_receipt = None
                if publishers is not None:
                    attempt_id = UUID(key.rsplit("/", 1)[-1].removesuffix(".parquet"))
                    raw_receipt = read_attempt(client, bucket, attempt_id)
                    if raw_receipt.publisher not in publishers:
                        continue
                receipt, rows = _read_edition(client, bucket, key)
            if raw_receipt is not None and receipt != raw_receipt:
                raise ValueError(f"Edition differs from its raw receipt at {key}")
            edition = PublishedEdition(receipt=receipt, key=key, published_at=item["LastModified"])
            if edition.available_at <= cutoff:
                editions.append((edition, rows))
    return sorted(editions, key=lambda entry: entry[0].key)


def read_edition(client: "S3Client", bucket: str, key: str, *, etag: str,
                 version_id: str | None = None) -> tuple[PublishedEdition, list[PriceRow | SpreadRow]]:
    """Read the exact edition identified by an S3 creation event and match its landed receipt."""
    if not re.fullmatch(rf"market-data/editions/v{SCHEMA_VERSION}/\d{{4}}-\d{{2}}-\d{{2}}/[0-9a-f-]{{36}}\.parquet", key):
        raise ValueError("Invalid market edition object key")
    if version_id is None:
        response = client.get_object(Bucket=bucket, Key=key)
    else:
        response = client.get_object(Bucket=bucket, Key=key, VersionId=version_id)
    with response["Body"] as stream:
        if response["ETag"].strip('"') != etag or (version_id is not None and response.get("VersionId") != version_id):
            raise ValueError(f"S3 creation event does not match the edition object at {key}")
        receipt, rows = _decode_edition(key, stream.read(), response.get("Metadata", {}))
    if receipt != read_attempt(client, bucket, receipt.attempt_id):
        raise ValueError(f"Edition differs from its raw receipt at {key}")
    edition = PublishedEdition(receipt=receipt, key=key, published_at=response["LastModified"])
    return edition, rows


def _read_edition(client: "S3Client", bucket: str, key: str) -> tuple[ResponseReceipt, list[PriceRow | SpreadRow]]:
    data, metadata = _edition_bytes(client, bucket, key)
    return _decode_edition(key, data, metadata)


def _edition_bytes(client: "S3Client", bucket: str, key: str) -> tuple[bytes, Mapping[str, str]]:
    response = client.get_object(Bucket=bucket, Key=key)
    with response["Body"] as stream:
        return stream.read(), response.get("Metadata", {})


def _decode_edition(key: str, data: bytes, metadata: Mapping[str, str]) -> tuple[ResponseReceipt, list[PriceRow | SpreadRow]]:
    try:
        receipt, rows = decode_table(data)
    except (PolarsError, SchemaError, ValueError) as error:
        raise ValueError(f"Invalid Parquet edition at {key} ({type(error).__name__})") from error
    if key != _edition_key(receipt) or metadata != _metadata(receipt):
        raise ValueError(f"Incorrect edition identity at {key}")
    return receipt, rows


def _metadata(receipt: ResponseReceipt) -> dict[str, str]:
    return {"schema-version": SCHEMA_VERSION, "attempt-id": str(receipt.attempt_id)}


def _day_prefix(day: date) -> str:
    return f"market-data/editions/v{SCHEMA_VERSION}/{day}/"


def _edition_key(receipt: ResponseReceipt) -> str:
    return f"{_day_prefix(receipt.delivery_day)}{receipt.attempt_id}.parquet"
