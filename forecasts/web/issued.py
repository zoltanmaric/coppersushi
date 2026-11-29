"""Collect a read-only snapshot of scheduled AWS forecasts for the offline viewer."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys

import boto3

from forecasts.inputs.input_types import Report
from forecasts.market import BERLIN
from forecasts.operations.artifacts import MissingArtifact, ObjectPin
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import read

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
    # Earlier pins are keyed by their final delivery date, inclusive.
    releases = [(end, settings_from_pin(path.read_text(), scheduled_live="yes"))
                for end, path in sorted(earlier_releases.items())]
    active = settings_from_pin(active_pin.model_dump_json(), scheduled_live="yes")
    releases.append((date.max, active))
    days = []
    day = start
    while day <= now.astimezone(BERLIN).date() + timedelta(days=1):
        settings = next(settings for end, settings in releases if day <= end)
        deadline = settings.deadline(day)
        if deadline > now:
            break
        row: Report = {"date": day.isoformat(), "deadline": deadline.isoformat()}
        try:
            edition = read(settings, day)
        except MissingArtifact as error:
            row["error"] = f"Missing required artifact: {error.key}"
        except ValueError as error:
            print(f"Validation failed for {day}: {error}", file=sys.stderr)
            row["error"] = "Edition, fit or first-read receipt failed validation. See the export log."
        else:
            row.update(issued=edition["issued_at"], observed=edition["availability"]["observed_at"],
                       fit=edition["run_id"], quantiles=edition["quantiles"], quarters=edition["quarters"])
        days.append(row)
        day += timedelta(days=1)
    return dict(checked_at=now.isoformat(), region=scheduler.meta.region_name, schedules=schedules, days=days)
