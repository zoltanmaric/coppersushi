"""Delivery dates and information boundary of an expanding monthly fit."""
from datetime import date, datetime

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
