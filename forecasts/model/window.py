"""Delivery dates and information boundary of an expanding monthly fit."""
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from itertools import groupby

from forecasts.config import scheduled_fit_date
from forecasts.date_range import DateRange
from forecasts.market import cutoff


class TrainingWindow(DateRange):
    """Training dates and the cutoff for the price actuals available to the model."""

    @property
    def label_cutoff_utc(self) -> datetime:
        return cutoff(self.end_exclusive)


def required_training_window(delivery_day: date, train_start: date) -> TrainingWindow:
    return TrainingWindow(start=train_start, end_exclusive=scheduled_fit_date(delivery_day))


def serving_periods(deliveries: DateRange, train_start: date) -> Iterator[tuple[TrainingWindow, DateRange]]:
    """Group consecutive delivery dates served by the same monthly fit."""
    for window, days in groupby(deliveries.days(), key=lambda day: required_training_window(day, train_start)):
        start = next(days)
        yield window, DateRange(start=start, end_exclusive=max(days, default=start) + timedelta(days=1))
