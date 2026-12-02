"""Preserve the S3 commit time of the first readable day manifest."""
from datetime import date, datetime
import gzip
from typing import TYPE_CHECKING

from botocore.exceptions import ClientError
from pydantic import AwareDatetime

from coppersushi.pipelines.cnec.models import DayManifest
from coppersushi.pipelines.data_sources.s3 import ConditionalWrite, put_once, write_condition
from coppersushi.pipelines.market_data.edition_models import object_visible_by

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import GetObjectOutputTypeDef


class FirstPublication(DayManifest):
    """First readable origin generation and its S3 modification second."""
    published_at: AwareDatetime

    @property
    def available_at(self) -> datetime:
        return object_visible_by(self.published_at)


def manifest_key(day: date) -> str:
    return f'data/cnec/v3/{day}/manifest.json'


def decode_manifest(response: "GetObjectOutputTypeDef", day: date) -> DayManifest:
    with response['Body'] as stream:
        body = stream.read()
    if response.get('ContentEncoding') == 'gzip':
        body = gzip.decompress(body)
    manifest = DayManifest.model_validate_json(body, strict=True)
    if manifest.day != day:
        raise ValueError(f'Expected a manifest for {day}; found {manifest.day}')
    return manifest


def _get(client: "S3Client", bucket: str, key: str) -> "GetObjectOutputTypeDef | None":
    try:
        return client.get_object(Bucket=bucket, Key=key)
    except ClientError as error:
        if error.response['Error']['Code'] in {'NoSuchKey', '404', 'NotFound'}:
            return None
        raise


def _observe(client: "S3Client", bucket: str, day: date) -> tuple[FirstPublication | None, str | None]:
    current = _get(client, bucket, manifest_key(day))
    if current is None:
        return None, None
    manifest = decode_manifest(current, day)
    key = f'market-data/decisions/cnec/first-publication/{day}.json'
    stored = _get(client, bucket, key)
    if stored is None:
        first = FirstPublication(**manifest.model_dump(), published_at=current['LastModified'])
        put_once(client, bucket, key, first.model_dump_json().encode())
    else:
        with stored['Body'] as stream:
            first = FirstPublication.model_validate_json(stream.read())
        if first.day != day or first.published_at > current['LastModified']:
            raise ValueError(f'First publication receipt conflicts with manifest for {day}')
    return first, current['ETag']


def first_publication(client: "S3Client", bucket: str, day: date) -> FirstPublication | None:
    """Verify today's pointer and recover its durable first edition if needed."""
    first, _ = _observe(client, bucket, day)
    return first


def replacement_condition(client: "S3Client", bucket: str, day: date) -> ConditionalWrite:
    """Keep the original readable manifest observable before replacing its pointer."""
    _, etag = _observe(client, bucket, day)
    return write_condition(etag)


def restore_manifest(client: "S3Client", bucket: str, day: date, backup_key: str) -> None:
    """Restore a saved manifest through the same receipt and ETag guard as publication."""
    backup = client.get_object(Bucket=bucket, Key=backup_key)
    manifest = decode_manifest(backup, day)
    condition = replacement_condition(client, bucket, day)
    client.put_object(
        Bucket=bucket, Key=manifest_key(day),
        Body=gzip.compress(manifest.model_dump_json().encode(), mtime=0),
        ContentType='application/json', ContentEncoding='gzip',
        CacheControl='public,max-age=60', Metadata=backup.get('Metadata', {}), **condition,
    )


if __name__ == '__main__':
    import argparse
    import boto3

    parser = argparse.ArgumentParser(description=restore_manifest.__doc__)
    parser.add_argument('command', choices=['restore'])
    parser.add_argument('day', type=date.fromisoformat)
    parser.add_argument('--bucket', required=True)
    parser.add_argument('--from-key', required=True)
    args = parser.parse_args()
    restore_manifest(boto3.client('s3'), args.bucket, args.day, args.from_key)
