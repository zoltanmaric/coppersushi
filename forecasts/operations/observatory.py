"""Publish the public price curve after the forecast reader verifies its receipt."""
import argparse
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import boto3
from coppersushi.pipelines.market_data.data_sources.forecast_actuals import refresh_edition
from coppersushi.pipelines.forecast_series import ForecastPoint, WitnessedSeries

from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import read_witnessed
from forecasts.operations.settings import Settings


def public_edition(settings: Settings, day: date) -> WitnessedSeries:
    """Read the fields approved for display from a verified live edition."""
    verified = read_witnessed(settings, day)
    edition = verified.edition
    return WitnessedSeries(date=edition.delivery_date, deadline=edition.deadline, issued=edition.issued_at,
                         observed=verified.receipt.observed_at, edition_sha256=verified.receipt.edition_sha256,
                         fit=edition.run_id, quantiles=edition.quantiles, points=[
                             ForecastPoint(utc=q.delivery_utc, q={"prices": q.prices, "reference": q.reference},
                                           actual=None) for q in edition.quarters
                         ])


def publish(settings: Settings, day: date) -> str:
    """Publish a witnessed forecast with the available realised prices."""
    if settings.replay is not None or settings.archive_bucket is None:
        raise ValueError("The Observatory requires a live forecast release")
    forecast = public_edition(settings, day)
    refresh_edition(boto3.client("s3"), settings.archive_bucket, day, witnessed=forecast)
    return f"data/forecasts/editions/{day.isoformat()}.json"


def _dates(first: date, last: date) -> Iterator[date]:
    if last < first:
        raise ValueError("Last delivery date must follow or equal the first")
    for offset in range((last - first).days + 1):
        yield first + timedelta(days=offset)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True, help="Operating release for all requested dates")
    parser.add_argument("--from-date", type=date.fromisoformat, required=True)
    parser.add_argument("--through-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    release = settings_from_pin(args.config_pin.read_text(), scheduled_live="yes")
    for delivery_day in _dates(args.from_date, args.through_date):
        print(publish(release, delivery_day), flush=True)
