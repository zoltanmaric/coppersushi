"""Publish immutable publisher editions and read every edition eligible at a cutoff."""
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from io import BytesIO
import re
from typing import TYPE_CHECKING
from uuid import UUID

import polars as pl
from botocore.exceptions import ClientError
from pandera.typing.polars import DataFrame
from pandera.errors import SchemaError
from polars.exceptions import PolarsError

from coppersushi.pipelines.data_sources.s3 import select_once
from coppersushi.pipelines.market_data.data_sources.responses import read_attempt
from coppersushi.pipelines.market_data.data_sources.parquet import SCHEMA_VERSION, EditionRows, decode_table, encode_table, validate_points
from coppersushi.pipelines.market_data.edition_models import PriceRow, PublishedEdition, SpreadRow, object_visible_by
from coppersushi.pipelines.market_data.epex_curves import CurveCapture, SilverCurves
from coppersushi.pipelines.market_data.response_models import ResponseReceipt

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


def publish_edition(client: "S3Client", bucket: str, receipt: ResponseReceipt,
                    rows: Sequence[PriceRow | SpreadRow] | SilverCurves, *, selection_key: str | None = None) -> UUID:
    """Publish after all data is durable, or return the competing receipt to resume."""
    key = _edition_key(receipt)
    if isinstance(rows, dict):
        capture = rows["curve_captures"]
        data = encode_table(receipt, capture)
        points = validate_points(capture, rows["curve_points"])
        buffer = BytesIO()
        points.write_parquet(buffer)
        try:
            client.put_object(Bucket=bucket, Key=_points_key(capture), Body=buffer.getvalue(), IfNoneMatch="*")
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            # Re-encoding may change Parquet bytes. Verify the original revision by its coordinates.
            _read_curves(client, bucket, capture)
    else:
        data = encode_table(receipt, rows)
    if selection_key is not None:
        # Only a validated candidate can win. Retry the same receipt if the
        # edition PUT succeeds but the completion checkpoint never lands.
        selected = select_once(client, bucket, selection_key, receipt.attempt_id)
        if selected != receipt.attempt_id:
            return selected
    try:
        client.put_object(Bucket=bucket, Key=key, Body=data, Metadata=_metadata(receipt), IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        saved_receipt, saved_rows = _read_edition(client, bucket, key)
        if isinstance(rows, dict):
            matches = isinstance(saved_rows, pl.DataFrame) and saved_rows.equals(rows["curve_captures"])
        else:
            matches = isinstance(saved_rows, list) and set(saved_rows) == set(rows)
        if saved_receipt != receipt or not matches:
            raise ValueError(f"Conflicting edition at {key}") from error
    return receipt.attempt_id


def read_editions(client: "S3Client", bucket: str, day: date,
                  cutoff: datetime, *, publishers: frozenset[str] | None = None) -> list[tuple[PublishedEdition, list[PriceRow | SpreadRow]]]:
    """Read price and spread editions, including validated tables with zero rows."""
    if cutoff.utcoffset() is None:
        raise ValueError("Edition discovery requires an aware cutoff")
    editions = []
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=_day_prefix(day))
    for page in pages:
        for item in page.get("Contents", []):
            key = item["Key"]
            if not key.endswith(".parquet") or object_visible_by(item["LastModified"]) > cutoff:
                continue
            attempt_id = UUID(key.rsplit("/", 1)[-1].removesuffix(".parquet"))
            raw_receipt = read_attempt(client, bucket, attempt_id)
            if raw_receipt.dataset == "day_ahead_auction_curves" or (
                    publishers is not None and raw_receipt.publisher not in publishers):
                continue
            receipt, rows = _read_edition(client, bucket, key)
            if receipt != raw_receipt or isinstance(rows, pl.DataFrame):
                raise ValueError(f"Edition differs from its raw receipt at {key}")
            edition = PublishedEdition(receipt=receipt, key=key, published_at=item["LastModified"])
            if edition.available_at <= cutoff:
                editions.append((edition, rows))
    return sorted(editions, key=lambda entry: entry[0].key)


def read_edition(client: "S3Client", bucket: str, key: str, *, etag: str,
                 version_id: str | None = None) -> tuple[PublishedEdition, list[PriceRow | SpreadRow] | SilverCurves]:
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
    if isinstance(rows, pl.DataFrame):
        return edition, _read_curves(client, bucket, rows)
    return edition, rows


def _points_key(capture: DataFrame[CurveCapture]) -> str:
    return f"market-data/curve-points/v{SCHEMA_VERSION}/{capture.item(0, 'revision_sha256')}.parquet"


def _read_curves(client: "S3Client", bucket: str, capture: DataFrame[CurveCapture]) -> SilverCurves:
    key = _points_key(capture)
    response = client.get_object(Bucket=bucket, Key=key)
    try:
        with response["Body"] as stream:
            points = validate_points(capture, pl.read_parquet(stream.read()))
    except (PolarsError, SchemaError, ValueError) as error:
        raise ValueError(f"Invalid curve points at {key}: {error}") from error
    return {"curve_captures": capture, "curve_points": points}


def _read_edition(client: "S3Client", bucket: str, key: str) -> tuple[ResponseReceipt, EditionRows]:
    response = client.get_object(Bucket=bucket, Key=key)
    with response["Body"] as stream:
        return _decode_edition(key, stream.read(), response.get("Metadata", {}))


def _decode_edition(key: str, data: bytes, metadata: Mapping[str, str]) -> tuple[ResponseReceipt, EditionRows]:
    try:
        receipt, rows = decode_table(data)
    except (PolarsError, SchemaError, ValueError) as error:
        raise ValueError(f"Invalid Parquet edition at {key}: {error}") from error
    if key != _edition_key(receipt) or metadata != _metadata(receipt):
        raise ValueError(f"Incorrect edition identity at {key}")
    return receipt, rows


def _metadata(receipt: ResponseReceipt) -> dict[str, str]:
    return {"schema-version": SCHEMA_VERSION, "attempt-id": str(receipt.attempt_id)}


def _day_prefix(day: date) -> str:
    return f"market-data/editions/v{SCHEMA_VERSION}/{day}/"


def _edition_key(receipt: ResponseReceipt) -> str:
    return f"{_day_prefix(receipt.delivery_day)}{receipt.attempt_id}.parquet"
