"""Exercise the actual inline Lambda with synthetic Budgets and Batch responses."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml


class BudgetTest(unittest.TestCase):
    def setUp(self):
        template = yaml.load(
            Path(__file__).with_name("guard.yaml").read_text(),
            Loader=yaml.BaseLoader,
        )
        code = template["Resources"]["Guard"]["Properties"]["Code"]["ZipFile"]
        self.batch = Mock()
        self.batch.describe_job_queues.return_value = {
            "jobQueues": [{"state": "ENABLED"}]
        }
        self.budgets = Mock()
        clients = {"budgets": self.budgets, "batch": self.batch}
        sdk = Mock()
        sdk.client.side_effect = lambda name, **kwargs: clients[name]
        namespace = {}
        with patch.dict(sys.modules, boto3=sdk):
            exec(code, namespace)
        self.handler = namespace["handler"]
        self.enterContext(
            patch.dict(os.environ, ACCOUNT="123456789012", BUDGET="cost", QUEUES="a,b")
        )

    def run_guard(self, *, amount):
        self.budgets.describe_budget.return_value = {
            "Budget": {
                "TimeUnit": "MONTHLY",
                "CalculatedSpend": {
                    "ActualSpend": {"Amount": amount, "Unit": "USD"}
                },
            }
        }
        self.handler({}, None)

    def test_rollover_never_reopens_a_queue(self):
        self.run_guard(amount="40")
        self.assertEqual(
            [c.kwargs for c in self.batch.update_job_queue.call_args_list],
            [dict(jobQueue=q, state="DISABLED") for q in ("a", "b")],
        )
        self.batch.terminate_job.assert_not_called()
        self.batch.reset_mock()
        self.run_guard(amount="0")
        self.run_guard(amount="39.99")
        self.batch.update_job_queue.assert_not_called()

    def test_stop_already_blocked_queues_including_second_page(self):
        self.batch.describe_job_queues.return_value = {
            "jobQueues": [{"state": "DISABLED"}]
        }

        def pages(*, jobQueue, jobStatus):
            yield {"jobSummaryList": []}
            if (jobQueue, jobStatus) in {("a", "RUNNING"), ("b", "SUBMITTED")}:
                yield {"jobSummaryList": [{"jobId": jobQueue + "-job"}]}

        self.batch.get_paginator.return_value.paginate.side_effect = pages
        self.run_guard(amount="50")
        self.batch.update_job_queue.assert_not_called()
        self.assertCountEqual(
            [c.kwargs["jobId"] for c in self.batch.terminate_job.call_args_list],
            ["a-job", "b-job"],
        )

    def test_missing_queue_does_not_spare_other_queue(self):
        self.batch.describe_job_queues.side_effect = [
            {"jobQueues": []},
            {"jobQueues": [{"state": "ENABLED"}]},
        ]
        with self.assertRaises(RuntimeError):
            self.run_guard(amount="49.99")
        self.batch.update_job_queue.assert_called_once_with(
            jobQueue="b", state="DISABLED"
        )
        self.batch.terminate_job.assert_not_called()

    def test_one_failed_stop_does_not_skip_other_jobs(self):
        def pages(*, jobQueue, jobStatus):
            if jobQueue == "a" and jobStatus == "RUNNING":
                yield {"jobSummaryList": [{"jobId": "first"}, {"jobId": "second"}]}

        self.batch.get_paginator.return_value.paginate.side_effect = pages
        self.batch.terminate_job.side_effect = [RuntimeError("busy"), None]
        with self.assertRaises(RuntimeError):
            self.run_guard(amount="51")
        self.assertEqual(self.batch.terminate_job.call_args.kwargs["jobId"], "second")

    def test_job_starting_during_scan_and_both_queues_blocked_first(self):
        started = False

        def pages(*, jobQueue, jobStatus):
            nonlocal started
            self.assertEqual(self.batch.update_job_queue.call_count, 2)
            if jobQueue == "a":
                if jobStatus == "RUNNABLE":
                    started = True
                if jobStatus == "RUNNING" and started:
                    yield {"jobSummaryList": [{"jobId": "just-started"}]}

        self.batch.get_paginator.return_value.paginate.side_effect = pages
        self.run_guard(amount="50")
        self.batch.terminate_job.assert_called_once()
        self.assertEqual(self.batch.terminate_job.call_args.kwargs["jobId"], "just-started")
