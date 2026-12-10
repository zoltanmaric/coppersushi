"""Issue and witness a forecast through separate Batch task roles."""
import os
from typing import cast
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from metaflow import FlowSpec, Parameter, step
from metaflow import batch  # type: ignore[attr-defined]  # Metaflow registers this decorator at import.

from forecasts.config import scheduled_fit_date
from forecasts.operations.artifacts import MissingArtifact
from forecasts.operations.flow_inputs import delivery_date, execution_settings, trace
from forecasts.operations.jobs import ApprovalPending, check, fit_record_path, issue, witness
from forecasts.operations.observatory import publish


class DeLuDailyIssue(FlowSpec):
    scheduled_at = cast(str, Parameter("scheduled_at", required=True))
    scheduled_live = cast(str, Parameter("scheduled_live", default="no"))
    config_pin = cast(str, Parameter("config_pin", default=os.environ.get("FORECAST_CONFIG_PIN")))
    check_only = cast(str, Parameter("check_only", default="no"))

    @batch(log_driver="awslogs", log_options=["awslogs-group:/coppersushi/forecast-operations/batch", "awslogs-stream-prefix:forecast"],
           cpu=1, memory=2048)
    @step
    def start(self) -> None:
        self.day = delivery_date(self.scheduled_at)
        if self.check_only not in ("yes", "no"):
            raise ValueError("check_only must be yes or no")
        settings = self.release_settings = execution_settings(self.config_pin, scheduled_live=self.scheduled_live)
        if self.check_only == "no":
            fit_day = scheduled_fit_date(self.day)
            while True:
                try:
                    issue(settings, self.day, trace())
                    break
                except (ApprovalPending, MissingArtifact) as exc:
                    if (settings.replay or self.day != fit_day or (isinstance(exc, MissingArtifact) and exc.key != fit_record_path(fit_day))
                            or datetime.now(ZoneInfo("Europe/Berlin")) >= settings.deadline(self.day)):
                        raise
                    time.sleep(30)
        self.next(self.end)

    @batch(log_driver="awslogs", log_options=["awslogs-group:/coppersushi/forecast-operations/batch", "awslogs-stream-prefix:forecast"],
           cpu=1, memory=2048, iam_role=os.environ.get("FORECAST_READER_ROLE"))
    @step
    def end(self) -> None:
        if self.check_only == "no":
            witness(self.release_settings, self.day, trace())
        else:
            check(self.release_settings, self.day, trace())
        print(f"Validated forecast for {self.day}", flush=True)
        if self.check_only == "no" and self.scheduled_live == "yes":
            try:
                publish(self.release_settings, self.day)
            except Exception as error:
                raise RuntimeError(f"Forecast validated for {self.day}. Observatory publication failed.") from error


if __name__ == "__main__":
    DeLuDailyIssue()
