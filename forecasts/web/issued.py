"""Collect a read-only snapshot of scheduled AWS forecasts for the offline viewer."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError

from coppersushi.pipelines.market_data.data_sources.forecast_actuals import with_actuals
from forecasts.inputs.input_types import Report
from forecasts.market import BERLIN, cutoff
from forecasts.operations.artifacts import MissingArtifact, ObjectPin
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.observatory import public_edition
from forecasts.operations.settings import Settings

GROUP = "coppersushi-forecast-operations"


def collect(start: date, earlier_releases: dict[date, Path]) -> Report:
    """Read every due delivery day from start, using its release and matching S3 receipt."""
    now = datetime.now(timezone.utc)
    scheduler = boto3.client("scheduler")
    schedules = []
    for name in ("monthly-fit", "daily-issue", "overdue-check"):
        item = scheduler.get_schedule(GroupName=GROUP, Name=name)
        workflow, version = item["Target"]["Arn"].split(":")[-2:]
        if not version.isdecimal():
            raise ValueError(f"{name} does not target a numbered workflow")
        schedules.append(dict(name=name, state=item["State"], expression=item["ScheduleExpression"],
                              zone=item["ScheduleExpressionTimezone"], workflow=workflow, version=version))
        if name == "daily-issue":
            parameters = json.loads(json.loads(item["Target"]["Input"])["Parameters"])
            active_pin = ObjectPin.model_validate_json(parameters["config_pin"])
    days = []
    tomorrow = now.astimezone(BERLIN).date() + timedelta(days=1)
    # The SLA cannot precede the 11:00 Berlin input cutoff. Before it, even a
    # release with unreadable settings cannot have a due edition for tomorrow.
    latest = tomorrow if now >= cutoff(tomorrow) else tomorrow - timedelta(days=1)
    for end, path in [*sorted(earlier_releases.items()), (date.max, None)]:
        last = min(end, latest)
        if start > last:
            continue
        try:
            pin = active_pin.model_dump_json() if path is None else path.read_text()
            settings = settings_from_pin(pin, scheduled_live="yes")
            settings.deadline(start)  # A live release must define its publication time.
        except (OSError, ValueError, BotoCoreError, ClientError) as error:
            while start <= last:
                reason = f"Release unavailable: {_diagnosis(error)}"
                if start == tomorrow:
                    reason = f"Publication deadline unknown. {reason}"
                days.append({"date": start.isoformat(), "error": reason})
                start += timedelta(days=1)
            continue
        while start <= last:
            if settings.deadline(start) <= now:
                days.append(_edition(settings, start))
            start += timedelta(days=1)
    return dict(checked_at=now.isoformat(), region=scheduler.meta.region_name, schedules=schedules, days=days)


def _edition(settings: Settings, day: date) -> Report:
    row: Report = {"date": day.isoformat(), "deadline": settings.deadline(day).isoformat()}
    try:
        forecast = public_edition(settings, day)
        if settings.archive_bucket is None:
            raise ValueError("Missing market archive for realised prices")
        return with_actuals(boto3.client("s3"), settings.archive_bucket, forecast).model_dump(mode="json", exclude_unset=True)
    except (ValueError, OSError, BotoCoreError, ClientError) as error:
        row["error"] = f"Verification failed: {_diagnosis(error)}"
    return row


def _diagnosis(error: Exception) -> str:
    # The offline file can be shared. Omit AWS account information, local paths,
    # credential-provider messages and raw validation input from its diagnostics.
    if isinstance(error, MissingArtifact):
        return f"Missing required artifact {error.key}"
    if isinstance(error, ValidationError):
        reasons = []
        for item in error.errors(include_input=False, include_context=False):
            field = ".".join(map(str, item["loc"])) or error.title
            reasons.append(f"{field}: {item['msg']}")
        return re.sub(r"s3://\S+", "S3 object", ", ".join(reasons))
    if isinstance(error, ClientError):
        return f"{error.operation_name}: {error.response['Error']['Code']}"
    if isinstance(error, OSError):
        return error.strerror or type(error).__name__
    if isinstance(error, ValueError):
        return re.sub(r"s3://\S+", "S3 object", str(error))
    return type(error).__name__
