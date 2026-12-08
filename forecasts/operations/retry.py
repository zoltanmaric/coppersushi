"""Retry a numbered live workflow with its original release configuration."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

import boto3

from forecasts.config import scheduled_fit_date
from forecasts.market import cutoff
from forecasts.operations.artifacts import ObjectPin
from forecasts.operations.flow_inputs import delivery_date, deployed_config_pin, deployed_parameter_defaults, release_description


def retry_live(states: Any, arn: str, pin: ObjectPin, scheduled_at: str, *,
               replacement_reason: str | None = None) -> str:
    """Start the immutable workflow only when the supplied pin matches its release."""
    if not re.fullmatch(r"arn:[^:]+:states:[^:]+:[0-9]{12}:stateMachine:DeLu(?:MonthlyFit|DailyIssue):[1-9][0-9]*", arn):
        raise ValueError("Live retry requires a numbered forecast state machine version ARN")
    if replacement_reason is not None and (not replacement_reason.strip() or ":DeLuMonthlyFit:" not in arn):
        raise ValueError("Replacement requires a reason and a numbered monthly workflow")
    day = delivery_date(scheduled_at)
    planned = cutoff(day)
    if datetime.fromisoformat(scheduled_at) != planned or datetime.now(timezone.utc) < planned:
        raise ValueError("Live retry requires the original 11:00 Berlin trigger after it was due")
    if ":DeLuMonthlyFit:" in arn and day != scheduled_fit_date(day):
        raise ValueError(f"Monthly fit retry requires first-of-month delivery, got {day}")
    workflow = states.describe_state_machine(stateMachineArn=arn)
    definition = json.loads(workflow["definition"])
    if (workflow.get("stateMachineArn") != arn or workflow.get("description") != release_description(pin)
            or deployed_config_pin(definition) != pin):
        raise ValueError(f"Workflow version does not match the supplied release pin: {arn}")
    inputs = {"scheduled_at": scheduled_at, "scheduled_live": "yes"}
    if replacement_reason is not None:
        if "replacement_reason" not in json.loads(deployed_parameter_defaults(definition)):
            raise ValueError("This workflow version does not support replacement fits")
        inputs["replacement_reason"] = replacement_reason
    parameters = json.dumps(inputs)
    response = states.start_execution(stateMachineArn=arn, input=json.dumps({"Parameters": parameters}))
    return response["executionArn"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow-arn", required=True)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--scheduled-at", required=True, help="Original planned instant with a UTC offset")
    parser.add_argument("--replacement-reason")
    args = parser.parse_args()
    pin = ObjectPin.model_validate_json(args.config_pin.read_bytes())
    print(retry_live(boto3.client("stepfunctions"), args.workflow_arn, pin, args.scheduled_at,
                     replacement_reason=args.replacement_reason))


if __name__ == "__main__":
    main()
