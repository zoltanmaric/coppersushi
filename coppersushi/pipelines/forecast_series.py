"""The DE–LU delivery-day price series served by the Forecast Observatory."""
from datetime import date, timedelta
from typing import Annotated, Self
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, FiniteFloat, StringConstraints, computed_field, model_validator

from coppersushi.pipelines.market_day import MarketDay

type Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
type RunId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{24}$")]

_BERLIN = ZoneInfo("Europe/Berlin")


class ForecastPoint(BaseModel):
    """Quantiles by method and the observed EUR/MWh at one delivery quarter."""

    utc: AwareDatetime
    q: dict[str, list[FiniteFloat]]
    actual: FiniteFloat | None
    missing: list[str] | None = None
    selected: str | None = None
    reason: str | None = None
    demand_update: AwareDatetime | None = None

    @computed_field
    def clock(self) -> str:
        return self.utc.astimezone(_BERLIN).strftime("%H:%M %Z")


class DailySeries(BaseModel):
    """The curves and observed quarters for one Berlin delivery day."""

    date: date
    quantiles: list[FiniteFloat]
    points: list[ForecastPoint]

    @model_validator(mode="after")
    def check_curves(self) -> Self:
        if len(self.quantiles) != 5 or any(not 0 < level < 1 for level in self.quantiles):
            raise ValueError("Expected five quantile levels between zero and one")
        if sorted(set(self.quantiles)) != self.quantiles:
            raise ValueError("Quantile levels must increase")
        if not self.points or not self.points[0].q:
            raise ValueError("Expected forecast quarters and methods")
        previous = None
        for point in self.points:
            utc = point.utc
            if (utc.utcoffset() != timedelta(0) or utc.minute % 15 or utc.second or utc.microsecond
                    or utc.astimezone(_BERLIN).date() != self.date or previous is not None and utc <= previous):
                raise ValueError("Expected ordered UTC delivery quarters for the selected Berlin day")
            previous = utc
            if point.q.keys() != self.points[0].q.keys():
                raise ValueError("Methods must agree across the delivery day")
            for curve in point.q.values():
                if len(curve) != len(self.quantiles) or curve != sorted(curve):
                    raise ValueError("Expected ordered forecast values for every quantile")
        return self


class WitnessedSeries(DailySeries):
    """Public delivery-day series with the evidence of its verified forecast."""

    deadline: AwareDatetime
    issued: AwareDatetime
    observed: AwareDatetime
    edition_sha256: Sha256
    fit: RunId

    @model_validator(mode="before")
    @classmethod
    def read_previous_edition(cls, value: object) -> object:
        # Previously published forecasts used quarters and did not carry realised prices.
        if isinstance(value, dict) and "quarters" in value and "points" not in value:
            return {**value, "points": [
                {"utc": row["delivery_utc"], "q": {"prices": row["prices"], "reference": row["reference"]},
                 "actual": None} for row in value["quarters"]
            ]}
        return value

    @model_validator(mode="after")
    def check_live_grid(self) -> Self:
        if [p.utc for p in self.points] != list(MarketDay.on(self.date).intervals()):
            raise ValueError(f"{self.date}: incomplete witnessed forecast grid")
        if self.points[0].q.keys() != {"prices", "reference"}:
            raise ValueError(f"{self.date}: expected prices and reference forecast curves")
        return self
