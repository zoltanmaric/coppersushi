"""Publish a witnessed forecast and the latest archived DE-LU prices in one dated series."""
import argparse
from datetime import date, timedelta
from typing import TYPE_CHECKING, cast

import boto3
from botocore.exceptions import ClientError

from coppersushi.pipelines.data_sources.s3 import write_condition
from coppersushi.pipelines.forecast_series import WitnessedSeries

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_CACHE = "public,max-age=300"


def with_actuals(client: "S3Client", bucket: str, forecast: WitnessedSeries) -> WitnessedSeries:
    """Run the Observatory graph with the delivery day and its authenticated archive."""
    from coppersushi.pipelines.kedro import execute
    from coppersushi.pipelines.market_data.data_sources.observatory import MarketArchive, create_pipeline

    return cast(WitnessedSeries, execute(create_pipeline(), market_archive=MarketArchive(client, bucket),
                                         witnessed_forecast=forecast))


def refresh_edition(client: "S3Client", bucket: str, day: date, *,
                    witnessed: WitnessedSeries | None = None) -> WitnessedSeries | None:
    """Rebuild the public series for a witnessed date and retry concurrent updates."""
    key = f"data/forecasts/editions/{day}.json"
    if witnessed is not None and witnessed.date != day:
        raise ValueError(f"Witnessed forecast differs for {day}")
    for _ in range(2):
        try:
            return _refresh(client, bucket, key, day, witnessed)
        except ClientError as error:
            if error.response["Error"]["Code"] not in {
                "ConditionalRequestConflict", "PreconditionFailed", "409", "412",
            }:
                raise
    return _refresh(client, bucket, key, day, witnessed)


def _refresh(client: "S3Client", bucket: str, key: str, day: date,
             witnessed: WitnessedSeries | None) -> WitnessedSeries | None:
    # Exact-prefix listing distinguishes an absent key with prefix-scoped S3 access.
    listing = client.list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1)
    if not any(item["Key"] == key for item in listing.get("Contents", [])):
        if witnessed is None:
            return None
        # Seed the verified forecast before reading prices. A simultaneous first price
        # poll either sees this object or has already committed the prices we now read.
        client.put_object(Bucket=bucket, Key=key, Body=witnessed.model_dump_json(exclude_unset=True).encode(),
                          IfNoneMatch="*", ContentType="application/json", CacheControl=_CACHE)
    stored = client.get_object(Bucket=bucket, Key=key)
    with stored["Body"] as stream:
        previous = stream.read()
    try:
        current = WitnessedSeries.model_validate_json(previous)
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Published Observatory edition differs for {day}: {error}") from error
    if current.date != day or (witnessed is not None and
            current.model_dump(exclude={"points": {"__all__": {"actual"}}}) !=
            witnessed.model_dump(exclude={"points": {"__all__": {"actual"}}})):
        raise ValueError(f"Published Observatory edition differs for {day}")
    result = with_actuals(client, bucket, current)
    body = result.model_dump_json(exclude_unset=True).encode()
    if body != previous:
        client.put_object(Bucket=bucket, Key=key, Body=body, **write_condition(stored["ETag"]),
                          ContentType="application/json", CacheControl=_CACHE)
    return result


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish realised prices for an inclusive range from the archive.")
    parser.add_argument("--bucket", required=True, help="Market archive and public delivery origin")
    parser.add_argument("--from-date", type=date.fromisoformat, required=True)
    parser.add_argument("--through-date", type=date.fromisoformat, required=True)
    options = parser.parse_args(args)
    if options.through_date < options.from_date:
        parser.error("--through-date precedes --from-date")
    client = boto3.client("s3")
    complete = True
    for offset in range((options.through_date - options.from_date).days + 1):
        day = options.from_date + timedelta(days=offset)
        try:
            edition = refresh_edition(client, options.bucket, day)
        except Exception as error:
            raise RuntimeError(f"{day}: could not publish archived SMARD actuals: {error}") from error
        if edition is None:
            complete = False
            print(f"{day}: no witnessed forecast", flush=True)
            continue
        observed = sum(point.actual is not None for point in edition.points)
        expected = len(edition.points)
        complete &= observed == expected
        print(f"{day}: {observed}/{expected} realised quarters published", flush=True)
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
