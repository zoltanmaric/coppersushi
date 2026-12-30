"""Enforce monthly AWS Batch spending thresholds for one account."""

import logging
import os
from decimal import Decimal

import boto3

logger = logging.getLogger(__name__)


def handler(event, context):
    """Block submissions at $40 and stop outstanding jobs at $50."""
    budget = boto3.client("budgets", region_name="us-east-1").describe_budget(
        AccountId=os.environ["ACCOUNT"], BudgetName=os.environ["BUDGET"]
    )["Budget"]
    actual = budget["CalculatedSpend"]["ActualSpend"]
    if budget["TimeUnit"] != "MONTHLY" or actual["Unit"] != "USD":
        raise ValueError("Expected a monthly USD budget")
    spend = Decimal(actual["Amount"])
    if not spend.is_finite():
        raise ValueError("Expected finite USD spending")
    print("Monthly USD usage:", spend)
    if spend < 40:
        return

    batch = boto3.client("batch", region_name="eu-west-1")
    failed = []
    queues = os.environ["QUEUES"].split(",")
    for queue in queues:
        try:
            (details,) = batch.describe_job_queues(jobQueues=[queue])["jobQueues"]
            if details["state"] == "ENABLED":
                batch.update_job_queue(jobQueue=queue, state="DISABLED")
                print("Blocked submissions:", queue)
        except Exception:
            logger.exception("Failed to block submissions to %s", queue)
            failed.append(queue)
    if spend >= 50:
        for queue in queues:
            try:
                stop_jobs(batch=batch, queue=queue)
            except Exception:
                logger.exception("Failed to stop jobs in %s", queue)
                failed.append(queue)
    if failed:
        raise RuntimeError(f"Budget control failed for {failed}")


def stop_jobs(*, batch, queue):
    """Only terminate IDs listed for the configured queue."""
    jobs = batch.get_paginator("list_jobs")
    seen = set()
    failed = []
    for state in ("SUBMITTED", "PENDING", "RUNNABLE", "STARTING", "RUNNING"):
        for page in jobs.paginate(jobQueue=queue, jobStatus=state):
            for job in page["jobSummaryList"]:
                job_id = job["jobId"]
                if job_id not in seen:
                    seen.add(job_id)
                    try:
                        batch.terminate_job(
                            jobId=job_id, reason="Monthly usage reached USD 50"
                        )
                    except Exception:
                        logger.exception("Failed to terminate job %s", job_id)
                        failed.append(job_id)
    if failed:
        raise RuntimeError(f"Could not stop jobs: {failed}")
    print("Jobs stopped or cancelled:", queue, len(seen))
