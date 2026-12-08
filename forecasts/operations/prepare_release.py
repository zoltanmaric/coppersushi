"""Verify and publish the immutable state machine versions for a live forecast release."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from typing import Any

import boto3

from forecasts.operations.approval import require_method_approval
from forecasts.operations.artifacts import Artifacts, ObjectPin
from forecasts.operations.flow_inputs import deployed_config_pin, release_description, settings_from_pin
from forecasts.provenance import ROOT

type Record = dict[str, Any]


def main() -> None:
    """Emit Terraform variables for the inspected image, settings pin, and workflow versions."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--config-pin", type=Path, required=True)
    args = parser.parse_args()
    pin = ObjectPin.model_validate_json(args.config_pin.read_bytes())
    settings = settings_from_pin(pin.model_dump_json(), scheduled_live="yes")
    if settings.mlflow_app is not None:
        require_method_approval(Artifacts(boto3.client("s3"), settings.bucket, None), settings,
                                settings.config, settings.image_digest)
    if settings.publication_time is None:
        raise ValueError("A scheduled release needs an agreed Berlin publication time")
    terraform = json.loads(subprocess.check_output(
        ["terraform", f"-chdir={ROOT}/forecasts/infra/aws", "output", "-json", f"-state={args.state.resolve()}"]
    ))
    outputs = {name: output["value"] for name, output in terraform.items()}
    if settings.bucket != pin.bucket or settings.bucket != outputs["operations_bucket"]:
        raise ValueError("The release pin and settings must use this deployment's operations bucket")
    image = f"{outputs['repository_url']}@{settings.image_digest}"
    print(json.dumps(bind_release(boto3.client("stepfunctions"), boto3.client("batch"), outputs, pin, image)))


def bind_release(states: Any, batch: Any, outputs: Record, pin: ObjectPin, image: str) -> Record:
    """Bind the deployed linear workflows to the approved image using numbered state machine versions."""
    queue = outputs["batch_job_queue_arn"]
    _, partition, _, region, account, _ = queue.split(":", 5)
    state_prefix = f"arn:{partition}:states:{region}:{account}:stateMachine:"
    batch_prefix = f"arn:{partition}:batch:{region}:{account}:job-definition/"
    worker, witness = outputs["batch_task_role_arn"], outputs["witness_task_role_arn"]
    workflows = {
        "monthly_fit_arn": (state_prefix + "DeLuMonthlyFit", {"start": worker, "end": worker}),
        "daily_issue_arn": (state_prefix + "DeLuDailyIssue", {"start": worker, "end": witness}),
    }
    revisions = {
        name: (arn, _verify_revision(states, batch, arn, roles, batch_prefix, queue,
                                     outputs["step_functions_role_arn"], image, pin))
        for name, (arn, roles) in workflows.items()
    }
    description = release_description(pin)
    versions = {
        name: _publish_version(states, arn, revision, description)
        for name, (arn, revision) in revisions.items()
    }
    return {"live_config_pin": pin.model_dump(mode="json"), "live_workflow_versions": versions}


def _verify_revision(states: Any, batch: Any, arn: str, roles: dict[str, str],
                     batch_prefix: str, queue: str, workflow_role: str, image: str, pin: ObjectPin) -> str:
    workflow = states.describe_state_machine(stateMachineArn=arn)
    revision = workflow.get("revisionId")
    if (not revision or workflow.get("stateMachineArn") != arn or workflow.get("status") != "ACTIVE"
            or workflow.get("type") != "STANDARD" or workflow.get("roleArn") != workflow_role):
        raise ValueError(f"Unexpected state machine revision or execution role: {arn}")
    definition = json.loads(workflow["definition"])
    steps = definition["States"]
    if (definition.get("StartAt") != "start" or set(steps) != set(roles)
            or steps["start"].get("Next") != "end" or steps["end"].get("End") is not True):
        raise ValueError(f"Expected the linear Metaflow workflow: {arn}")
    if deployed_config_pin(definition) != pin:
        raise ValueError(f"Deployed workflow defaults use another settings pin: {arn}")
    partition = arn.split(":")[1]
    for name, step in steps.items():
        params = step.get("Parameters", {})
        job = params.get("JobDefinition", "")
        if (step.get("Type") != "Task" or step.get("Resource") != f"arn:{partition}:states:::batch:submitJob.sync"
                or not re.fullmatch(re.escape(batch_prefix) + r"[A-Za-z0-9_-]+:[1-9][0-9]*", job)
                or set(params) & {"JobDefinition.$", "EcsPropertiesOverride", "EcsPropertiesOverride.$"}
                or params.get("JobQueue") not in {queue, queue.rsplit("/", 1)[-1]} or "JobQueue.$" in params):
            raise ValueError(f"Expected a static Batch job definition revision and forecast queue: {arn}/{name}")
        definitions = batch.describe_job_definitions(jobDefinitions=[job])["jobDefinitions"]
        if len(definitions) != 1 or definitions[0].get("jobDefinitionArn") != job:
            raise ValueError(f"Cannot resolve the exact Batch job definition revision: {arn}/{name}")
        job_definition = definitions[0]
        container = job_definition.get("containerProperties", {})
        if (job_definition.get("status") != "ACTIVE" or job_definition.get("type") != "container"
                or job_definition.get("platformCapabilities") != ["FARGATE"]
                or container.get("image") != image or container.get("jobRoleArn") != roles[name]):
            raise ValueError(f"Batch image, Fargate platform, or task role disagrees with release: {arn}/{name} ({job})")
    return revision


def _publish_version(states: Any, arn: str, revision: str, description: str) -> str:
    published = states.publish_state_machine_version(stateMachineArn=arn, revisionId=revision, description=description)
    version = published["stateMachineVersionArn"]
    if not re.fullmatch(re.escape(arn) + r":[1-9][0-9]*", version):
        raise ValueError(f"Expected a numbered Step Functions version: {version}")
    bound = states.describe_state_machine(stateMachineArn=version, includedData="METADATA_ONLY")
    if (bound.get("stateMachineArn") != version or bound.get("revisionId") != revision
            or bound.get("description") != description):
        raise ValueError(f"Published version does not match the verified revision and settings: {version}")
    return version


if __name__ == "__main__":
    main()
