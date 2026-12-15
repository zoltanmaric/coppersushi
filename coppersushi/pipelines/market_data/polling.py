"""Plan publisher work from the scheduled instant, including delayed invocations."""
from datetime import date, datetime, time, timedelta
from typing import Literal, get_args
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict

from coppersushi.pipelines.market_data.response_models import AuctionZone, EpexZone, MarketZone, Publisher

BERLIN = ZoneInfo("Europe/Berlin")
FIRST_RESULTS = time(12, 55)
DAY = timedelta(days=1)
MarketScope = MarketZone | Literal["CORE"]


def publisher_scopes(publisher: Publisher) -> tuple[MarketScope, ...]:
    if publisher == "jao":
        return ("CORE",)
    if publisher == "smard":
        return ("DE-LU",)
    return get_args(EpexZone if publisher == "epex" else AuctionZone)


def publication_deadline(publisher: Publisher, delivery: date) -> datetime:
    """SMARD allows two hours after gate closure. Other feeds use the afternoon cutoff."""
    cutoff = time(14) if publisher == "smard" else time(18, 30)
    return datetime.combine(delivery - DAY, cutoff, tzinfo=BERLIN)


class ScheduledPoll(BaseModel):
    """One shared collector tick. The local date comes from Scheduler, never the retry clock."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    publisher: Publisher
    scheduled_at: AwareDatetime
    scheduled_poll: Literal[True]

    @property
    def local(self) -> datetime:
        return self.scheduled_at.astimezone(BERLIN)

    @property
    def auction_day(self) -> date:
        return self.local.date() if self.local.time() >= FIRST_RESULTS else self.local.date() - DAY

    def days(self) -> tuple[date, ...]:
        """Newest first. Keep delivery-day price gaps eligible through local midnight."""
        newest = self.auction_day + DAY
        if self.publisher == "epex":
            return newest, self.auction_day, self.auction_day - DAY
        return (newest,) if newest == self.local.date() else (newest, self.local.date())

    def possible_days(self) -> tuple[date, ...]:
        """Include the previous oldest EPEX date until discovery confirms it has expired."""
        days = self.days()
        return (*days, days[-1] - DAY) if self.publisher == "epex" else days

    def refresh(self, delivery: date) -> datetime:
        """A new revision check reopens complete scopes. Other ticks only fill gaps."""
        if self.publisher == "epex":
            return datetime.combine(min(self.auction_day, delivery + DAY), FIRST_RESULTS, tzinfo=BERLIN)
        start = datetime.combine(delivery - DAY, FIRST_RESULTS, tzinfo=BERLIN)
        afternoon = [start.replace(hour=h, minute=m) for h in range(13, 19) for m in (10, 40)]
        morning = [(start + DAY).replace(hour=h, minute=m) for h in (9, 10) for m in (10, 25, 40, 55)]
        return max(t for t in (start, *afternoon, *morning) if t <= self.local)

    def deadline(self, delivery: date) -> datetime:
        return publication_deadline(self.publisher, delivery)
