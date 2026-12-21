"""Keep live retries and new workflow inputs bound to the deployed release."""
import json
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from forecasts.operations.artifacts import ObjectPin
from forecasts.operations.daily_flow import DeLuDailyIssue
from forecasts.operations.flow_inputs import execution_settings
from forecasts.operations.retry import retry_live

ARN = "arn:aws:states:eu-west-1:123456789012:stateMachine:DeLuDailyIssue:1"
PIN = ObjectPin(bucket="operations", key="inputs/settings.json", version_id="expected", sha256="d" * 64)
DEFAULTS = json.dumps({"config_pin": PIN.model_dump_json()})


class TestRetry(TestCase):
    def setUp(self) -> None:
        start_parameters = {"ContainerOverrides": {"Environment": [
            {"Name": "METAFLOW_DEFAULT_PARAMETERS", "Value": DEFAULTS},
        ]}}
        self.states = Mock()
        self.states.describe_state_machine.return_value = {
            "stateMachineArn": ARN, "description": f"forecast-settings-sha256:{PIN.sha256}",
            "definition": json.dumps({"States": {"start": {"Parameters": start_parameters}}}),
        }

    def test_live_retry_does_not_override_the_older_runtime(self) -> None:
        self.states.start_execution.return_value = {"executionArn": "started"}
        scheduled = "2025-11-30T10:00:00Z"
        self.assertEqual(retry_live(self.states, ARN, PIN, scheduled), "started")
        self.states.describe_state_machine.assert_called_once_with(stateMachineArn=ARN)
        request = self.states.start_execution.call_args.kwargs
        self.assertEqual(request["stateMachineArn"], ARN)
        self.assertEqual(json.loads(json.loads(request["input"])["Parameters"]),
                         {"scheduled_at": scheduled, "scheduled_live": "yes"})

    def test_replacement_requires_a_numbered_monthly_workflow_that_accepts_it(self) -> None:
        scheduled = "2025-11-30T10:00:00Z"
        reason = "Corrected archive evidence"
        with self.assertRaisesRegex(ValueError, "numbered monthly workflow"):
            retry_live(self.states, ARN, PIN, scheduled, replacement_reason=reason)
        monthly = ARN.replace("DailyIssue", "MonthlyFit")
        definition = self.states.describe_state_machine.return_value
        definition["stateMachineArn"] = monthly
        with self.assertRaisesRegex(ValueError, "does not support replacement"):
            retry_live(self.states, monthly, PIN, scheduled, replacement_reason=reason)
        self.states.start_execution.assert_not_called()
        extra = json.loads(definition["definition"])
        extra["States"]["start"]["Parameters"]["ContainerOverrides"]["Environment"][0]["Value"] = json.dumps(
            json.loads(DEFAULTS) | {"replacement_reason": ""}
        )
        definition["definition"] = json.dumps(extra)
        self.states.start_execution.return_value = {"executionArn": "started"}
        self.assertEqual(retry_live(self.states, monthly, PIN, scheduled, replacement_reason=reason), "started")
        request = json.loads(self.states.start_execution.call_args.kwargs["input"])
        self.assertEqual(json.loads(request["Parameters"])["replacement_reason"], reason)

    def test_early_or_wrong_trigger_cannot_claim_an_edition(self) -> None:
        for at in ("2099-11-30T10:00:00Z", "2025-11-30T09:00:00Z"):
            with self.subTest(at=at), self.assertRaisesRegex(ValueError, "11:00 Berlin trigger"):
                retry_live(self.states, ARN, PIN, at)
        self.states.start_execution.assert_not_called()

    def test_pin_mismatch_fails_before_starting_a_live_retry(self) -> None:
        for update in ({"sha256": "e" * 64}, {"version_id": "another-version"}):
            with self.subTest(update=update):
                with self.assertRaisesRegex(ValueError, "does not match the supplied release pin"):
                    retry_live(self.states, ARN, PIN.model_copy(update=update), "2025-11-30T10:00:00Z")
                self.states.start_execution.assert_not_called()

    def test_runtime_rejects_an_override_before_reading_settings(self) -> None:
        with patch.dict(os.environ, {"METAFLOW_DEFAULT_PARAMETERS": DEFAULTS}):
            with patch("forecasts.operations.flow_inputs._read_settings") as load:
                changed = PIN.model_copy(update={"version_id": "another-version"})
                with self.assertRaisesRegex(ValueError, "disagrees with the deployed workflow"):
                    execution_settings(changed.model_dump_json(), scheduled_live="yes")
                load.assert_not_called()
                for live in ("yes", "no"):
                    self.assertIs(execution_settings(PIN.model_dump_json(), scheduled_live=live), load.return_value)
                    load.assert_called_with(PIN, scheduled_live=live)

    def test_check_only_uses_the_settings_validated_by_start(self) -> None:
        flow = SimpleNamespace(scheduled_at="2026-11-30T10:15:00Z", check_only="yes",
                               config_pin=PIN.model_dump_json(), scheduled_live="yes", next=Mock(), end=Mock())
        with patch("forecasts.operations.daily_flow.execution_settings") as load:
            DeLuDailyIssue.start(flow)
            load.assert_called_once_with(flow.config_pin, scheduled_live="yes")
            flow.next.assert_called_once_with(flow.end)
        with (patch("forecasts.operations.daily_flow.check") as check,
              patch("forecasts.operations.daily_flow.publish") as publish,
              patch("forecasts.operations.daily_flow.trace") as trace):
            DeLuDailyIssue.end(flow)
            check.assert_called_once_with(load.return_value, flow.day, trace.return_value)
            publish.assert_not_called()
