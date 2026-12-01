"""Scheduled publication inputs and outcomes."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from coppersushi.pipelines.market_day import MARKET_TZ
from coppersushi.pipelines.market_day import MarketDay


class PublicationDeadline(BaseModel):
    """Local cutoff on the calendar day before delivery."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    timezone: ZoneInfo

    def on(self, scheduled_day: date) -> datetime:
        return datetime.combine(scheduled_day, time(self.hour, self.minute), tzinfo=self.timezone)


class PublicationJob(BaseModel):
    """Scheduled instant pins the delivery day across delayed executions and retries."""
    model_config = ConfigDict(extra='forbid')
    started_at: AwareDatetime

    @property
    def day(self) -> MarketDay:
        return MarketDay.on(self.started_at.astimezone(MARKET_TZ).date() + timedelta(days=1))


class PublicationResult(BaseModel):
    """Readiness drives the workflow's wait loop; unexpected failures still raise."""
    ready: bool
    day: str
    awaiting_attribution: bool = False
    expired: bool = False


