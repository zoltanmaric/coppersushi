"""Half-open ranges of calendar dates."""
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator


class DateRange(BaseModel):
    """Calendar dates from start up to, but excluding, end_exclusive."""
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    start: date
    end_exclusive: date

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start >= self.end_exclusive:
            raise ValueError("A date range must include at least one day")
        return self

    def days(self) -> Iterator[date]:
        return (self.start + timedelta(days=i) for i in range((self.end_exclusive - self.start).days))
