"""Delivery dates and information boundary of an expanding monthly fit."""
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, model_validator
from typing import Self

from forecasts.config import RunConfig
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


def monthly_training_window(delivery_day: date, config: RunConfig) -> TrainingWindow:
    """Resolve the expanding monthly window for a replay delivery day."""
    if not config.evaluation_start <= delivery_day < config.end_exclusive:
        raise ValueError(f"{delivery_day} is outside the configured evaluation period")
    first_delivery = delivery_day.replace(day=1)
    return TrainingWindow(start=config.train_start, end_exclusive=first_delivery)
