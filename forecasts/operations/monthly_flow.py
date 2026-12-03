"""Deploy this workflow with Metaflow step-functions create."""
import os
from typing import cast

from metaflow import FlowSpec, Parameter, step
from metaflow import batch  # type: ignore[attr-defined]  # Metaflow registers this decorator at import.

from forecasts.config import scheduled_fit_date
from forecasts.operations.flow_inputs import delivery_date, execution_settings, trace
from forecasts.operations.jobs import fit


class DeLuMonthlyFit(FlowSpec):
    scheduled_at = cast(str, Parameter("scheduled_at", required=True))
    scheduled_live = cast(str, Parameter("scheduled_live", default="no"))
    replacement_reason = cast(str, Parameter("replacement_reason", default=""))
    config_pin = cast(str, Parameter("config_pin", default=os.environ.get("FORECAST_CONFIG_PIN")))

    @batch(log_driver="awslogs", log_options=["awslogs-group:/coppersushi/forecast-operations/batch", "awslogs-stream-prefix:forecast"],
           cpu=1, memory=4096)
    @step
    def start(self) -> None:
        day = delivery_date(self.scheduled_at)
        if day != scheduled_fit_date(day):
            raise ValueError(f"Monthly training requires first-of-month delivery, got {day}")
        self.fit_result = fit(execution_settings(self.config_pin, scheduled_live=self.scheduled_live), day, trace(),
                              reason=self.replacement_reason or None)
        self.next(self.end)

    @batch(log_driver="awslogs", log_options=["awslogs-group:/coppersushi/forecast-operations/batch", "awslogs-stream-prefix:forecast"],
           cpu=1, memory=2048)
    @step
    def end(self) -> None:
        print(self.fit_result)


if __name__ == "__main__":
    DeLuMonthlyFit()
