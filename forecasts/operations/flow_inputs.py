"""Resolve the pinned operating configuration and the scheduler's Berlin delivery date."""
import json
import os
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import boto3
from metaflow import current
from pydantic import AwareDatetime, TypeAdapter

from forecasts.operations.artifacts import Artifacts, ObjectPin

from forecasts.operations.settings import Settings


def release_description(pin: ObjectPin) -> str:
    """Link a numbered workflow version to its approved settings digest."""
    return f"forecast-settings-sha256:{pin.sha256}"


def _default_config_pin(defaults: str) -> ObjectPin:
    value = json.loads(defaults).get("config_pin")
    if not isinstance(value, str):
        raise ValueError("Metaflow workflow has no deployed configuration pin")
    return ObjectPin.model_validate_json(value)


def deployed_config_pin(definition: dict[str, Any]) -> ObjectPin:
    return _default_config_pin(deployed_parameter_defaults(definition))


def deployed_parameter_defaults(definition: dict[str, Any]) -> str:
    """Read parameter defaults from the numbered workflow's start task."""
    start = definition["States"]["start"]
    environment = start["Parameters"]["ContainerOverrides"]["Environment"]
    defaults = [value["Value"] for value in environment if value["Name"] == "METAFLOW_DEFAULT_PARAMETERS"]
    if len(defaults) != 1:
        raise ValueError("Expected exactly one Metaflow default parameter environment")
    return str(defaults[0])


def execution_settings(value: str, *, scheduled_live: str) -> Settings:
    """Reject execution input that disagrees with the pin deployed with the image."""
    supplied = ObjectPin.model_validate_json(value)
    if supplied != _default_config_pin(os.environ.get("METAFLOW_DEFAULT_PARAMETERS", "{}")):
        raise ValueError("Execution configuration pin disagrees with the deployed workflow")
    return _read_settings(supplied, scheduled_live=scheduled_live)


def settings_from_pin(value: str, *, scheduled_live: str = "no") -> Settings:
    return _read_settings(ObjectPin.model_validate_json(value), scheduled_live=scheduled_live)


def _read_settings(pin: ObjectPin, *, scheduled_live: str) -> Settings:
    raw = Artifacts(boto3.client("s3"), pin.bucket, None).pinned(pin).data
    settings = Settings.model_validate_json(raw)
    if scheduled_live not in {"yes", "no"} or (scheduled_live == "yes" and settings.replay is not None):
        raise ValueError("Live schedule requires production settings")
    return settings


def delivery_date(scheduled_at: str) -> date:
    instant = TypeAdapter(AwareDatetime).validate_python(scheduled_at)
    return instant.astimezone(ZoneInfo("Europe/Berlin")).date() + timedelta(days=1)


def trace() -> dict[str, str]:
    if current.flow_name is None or current.run_id is None or current.pathspec is None:
        raise RuntimeError("Forecast trace requires a running Metaflow task")
    return {"workflow": current.flow_name, "run": current.run_id, "task": current.pathspec,
            "batch_job": os.environ["AWS_BATCH_JOB_ID"]}
