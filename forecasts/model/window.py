"""Delivery dates and information boundary of an expanding monthly fit."""
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, model_validator
from typing import Self

from forecasts.market import cutoff


class TrainingWindow(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    start: date
    end_exclusive: date

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start >= self.end_exclusive:
            raise ValueError("Training must begin before the first forecast delivery day")
        return self

    @property
    def label_cutoff_utc(self) -> datetime:
        return cutoff(self.end_exclusive)


def scheduled_fit_date(delivery_day: date) -> date:
    """The current refit policy serves each month with its first delivery day's fit."""
    return delivery_day.replace(day=1)


def required_training_window(delivery_day: date, train_start: date) -> TrainingWindow:
    return TrainingWindow(start=train_start, end_exclusive=scheduled_fit_date(delivery_day))
