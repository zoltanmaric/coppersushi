"""Plan the training and delivery dates for each historical model version."""
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from forecasts.config import RunConfig
from forecasts.date_range import DateRange
from forecasts.model.window import TrainingWindow, serving_periods


class BacktestWindow(BaseModel):
    """The training history and forecast dates assigned to one model version."""
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    training_window: TrainingWindow
    forecast_period: DateRange

    @model_validator(mode="after")
    def serves_deliveries(self) -> Self:
        if self.forecast_period.start < self.training_window.end_exclusive:
            raise ValueError("The forecast period overlaps the training window")
        return self


def build_backtest_windows(config: RunConfig) -> dict[TrainingWindow, BacktestWindow]:
    """Assign each evaluation day to its model version’s expanding training window."""
    evaluation = DateRange(start=config.evaluation_start, end_exclusive=config.end_exclusive)
    return {window: BacktestWindow(training_window=window, forecast_period=period)
            for window, period in serving_periods(evaluation, config.train_start)}
