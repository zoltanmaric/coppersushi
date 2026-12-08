"""Verify the scheduler can bind only inspected immutable workflow revisions."""
from typing import Any
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import Mock

from botocore.exceptions import ClientError

from forecasts.operations.artifacts import ObjectPin
from forecasts.operations.prepare_release import bind_release


ACCOUNT = "123456789012"
REGION = "eu-west-1"
STATE_PREFIX = f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:"
BATCH_PREFIX = f"arn:aws:batch:{REGION}:{ACCOUNT}:job-definition/"
ROLE_PREFIX = f"arn:aws:iam::{ACCOUNT}:role/"
MONTHLY = STATE_PREFIX + "DeLuMonthlyFit"
DAILY = STATE_PREFIX + "DeLuDailyIssue"
REPO = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/forecast"
IMAGE = f"{REPO}@sha256:{'a' * 64}"
QUEUE = f"arn:aws:batch:{REGION}:{ACCOUNT}:job-queue/forecast"
JOB_WORKER = BATCH_PREFIX + "metaflow_worker:4"
JOB_WITNESS = BATCH_PREFIX + "metaflow_witness:2"
OUTPUTS = {
    "batch_job_queue_arn": QUEUE, "batch_task_role_arn": ROLE_PREFIX + "worker",
    "witness_task_role_arn": ROLE_PREFIX + "witness", "step_functions_role_arn": ROLE_PREFIX + "workflow",
}
PIN = ObjectPin(bucket="forecast-operations", key=f"inputs/{'d' * 64}/settings.json",
                version_id="settings-version", sha256="d" * 64)
DESCRIPTION = f"forecast-settings-sha256:{PIN.sha256}"


class TestPrepareRelease(TestCase):
    def setUp(self) -> None:
        self.states = Mock()
        self.batch = Mock()
        self.definitions = {
            MONTHLY: self._workflow(MONTHLY, JOB_WORKER),
            DAILY: self._workflow(DAILY, JOB_WITNESS),
        }
        self.jobs: dict[str, Any] = {
            job: {"jobDefinitionArn": job, "type": "container", "status": "ACTIVE", "platformCapabilities": ["FARGATE"],
                  "containerProperties": {"image": IMAGE, "jobRoleArn": OUTPUTS[role]}}
            for job, role in ((JOB_WORKER, "batch_task_role_arn"), (JOB_WITNESS, "witness_task_role_arn"))
        }
        self.published: dict[str, dict[str, str]] = {}
        self.states.describe_state_machine.side_effect = self._describe_workflow
        self.states.publish_state_machine_version.side_effect = self._publish
        self.batch.describe_job_definitions.side_effect = self._describe_jobs

    def test_returns_terraform_pins_bound_to_verified_revisions(self) -> None:
        result = bind_release(self.states, self.batch, OUTPUTS, PIN, IMAGE)
        self.assertEqual(result, {"live_config_pin": PIN.model_dump(mode="json"),
                                  "live_workflow_versions": {"monthly_fit_arn": MONTHLY + ":7",
                                                             "daily_issue_arn": DAILY + ":7"}})
        for workflow in (MONTHLY, DAILY):
            self.states.publish_state_machine_version.assert_any_call(
                stateMachineArn=workflow, revisionId=self.definitions[workflow]["revisionId"], description=DESCRIPTION
            )
        # Editing the unqualified machine cannot change the recorded numbered version.
        self.definitions[DAILY]["definition"] = "{}"
        self.definitions[DAILY]["revisionId"] = "new-mutable-revision"
        self.assertEqual(self.published[DAILY + ":7"]["revisionId"], "DeLuDailyIssue-revision")

    def test_refuses_mismatched_image_before_publishing_either_workflow(self) -> None:
        self.jobs[JOB_WITNESS]["containerProperties"]["image"] = f"{REPO}@sha256:{'b' * 64}"
        with self.assertRaisesRegex(ValueError, "Batch image.*DeLuDailyIssue/end"):
            bind_release(self.states, self.batch, OUTPUTS, PIN, IMAGE)
        self.states.publish_state_machine_version.assert_not_called()

    def test_refuses_unqualified_batch_revision(self) -> None:
        self.definitions[DAILY] = self._workflow(DAILY, JOB_WITNESS.rsplit(":", 1)[0])
        with self.assertRaisesRegex(ValueError, "static Batch job definition revision.*DeLuDailyIssue/end"):
            bind_release(self.states, self.batch, OUTPUTS, PIN, IMAGE)
        self.states.publish_state_machine_version.assert_not_called()

    def test_conflict_from_redeploy_prevents_a_release_binding(self) -> None:
        self.states.publish_state_machine_version.side_effect = ClientError(
            {"Error": {"Code": "ConflictException", "Message": "Revision changed"}}, "PublishStateMachineVersion"
        )
        with self.assertRaisesRegex(ClientError, "Revision changed"):
            bind_release(self.states, self.batch, OUTPUTS, PIN, IMAGE)
        self.assertEqual(self.published, {})

    def test_refuses_reused_version_for_another_settings_digest(self) -> None:
        bind_release(self.states, self.batch, OUTPUTS, PIN, IMAGE)
        changed = PIN.model_copy(update={"sha256": "e" * 64})
        self.definitions[MONTHLY] = self._workflow(MONTHLY, JOB_WORKER, changed)
        self.definitions[DAILY] = self._workflow(DAILY, JOB_WITNESS, changed)
        with self.assertRaisesRegex(ValueError, "Published version does not match"):
            bind_release(self.states, self.batch, OUTPUTS, changed, IMAGE)

    def test_refuses_same_image_workflow_deployed_with_another_pin(self) -> None:
        changed = PIN.model_copy(update={"version_id": "another-version"})
        self.definitions[DAILY] = self._workflow(DAILY, JOB_WITNESS, changed)
        with self.assertRaisesRegex(ValueError, "Deployed workflow defaults use another settings pin"):
            bind_release(self.states, self.batch, OUTPUTS, PIN, IMAGE)
        self.states.publish_state_machine_version.assert_not_called()

    def _describe_workflow(self, *, stateMachineArn: str, includedData: str | None = None) -> dict:
        if includedData == "METADATA_ONLY":
            return deepcopy(self.published[stateMachineArn])
        return deepcopy(self.definitions[stateMachineArn])

    def _describe_jobs(self, *, jobDefinitions: list[str]) -> dict:
        return {"jobDefinitions": [deepcopy(self.jobs[job]) for job in jobDefinitions if job in self.jobs]}

    def _publish(self, *, stateMachineArn: str, revisionId: str, description: str) -> dict:
        self.assertEqual(self.definitions[stateMachineArn]["revisionId"], revisionId)
        version = stateMachineArn + ":7"
        self.published.setdefault(version, {"stateMachineArn": version, "revisionId": revisionId,
                                            "description": description})
        return {"stateMachineVersionArn": version}

    @staticmethod
    def _workflow(arn: str, final_job: str, pin: ObjectPin = PIN) -> dict:
        states: dict[str, Any] = {
            name: {"Type": "Task", "Resource": "arn:aws:states:::batch:submitJob.sync",
                   "Parameters": {"JobDefinition": job, "JobQueue": "forecast"}}
            for name, job in (("start", JOB_WORKER), ("end", final_job))
        }
        states["start"]["Next"] = "end"
        states["start"]["Parameters"]["ContainerOverrides"] = {"Environment": [
            {"Name": "METAFLOW_DEFAULT_PARAMETERS", "Value": json.dumps({"config_pin": pin.model_dump_json()})},
        ]}
        states["end"]["End"] = True
        return {"stateMachineArn": arn, "revisionId": f"{arn.rsplit(':', 1)[-1]}-revision", "status": "ACTIVE",
                "type": "STANDARD", "roleArn": OUTPUTS["step_functions_role_arn"],
                "definition": json.dumps({"StartAt": "start", "States": states})}
