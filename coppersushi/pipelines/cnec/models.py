"""Day-scoped domain data consumed by the browser renderer."""
from datetime import date
from typing import Literal, Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from pydantic.json_schema import SkipJsonSchema
from coppersushi.pipelines.data_model.market import CoreZone
from coppersushi.pipelines.market_data.resolution import PriceResult

Coordinates = Annotated[list[float], Field(min_length=2, max_length=2)]


class Contract(BaseModel):
    """Prepared-publication models reject fields outside the shared contract."""
    model_config = ConfigDict(extra='forbid')

class ZoneGeometry(Contract):
    """Display boundary and interior label anchor shared by every interval."""
    zone: CoreZone
    name: str
    rings: list[list[Coordinates]]
    centre: Coordinates

class ElementGeometry(Contract):
    """Resolved physical element in its publisher's orientation."""
    branch_id: str
    kind: Literal['line', 'transformer']
    endpoints: Annotated[list[Coordinates], Field(min_length=2, max_length=2)]

class BindingRow(Contract):
    """One physical binding publication with its country sensitivities."""
    source_id: int
    eic: str = Field(pattern=r"^[A-Z0-9-]{16}$")
    name: str
    direction: str
    contingency: str | None
    shadow_price: float
    ram: float | None
    capacity: float | None
    geometry: str | None
    ptdfs: dict[CoreZone, float]

class CountryCap(Contract):
    """Inferred Polish cap and its signed effect on the Polish price."""
    source_id: Literal[-1, -2]
    name: str
    direction: str
    capacity: float
    shadow_price: float
    delta: float

from coppersushi.pipelines.cnec.reserves import PolishReserves


class MarketInterval(Contract):
    """Published values for one UTC interval, labelled in market local time."""
    index: int = Field(ge=0)
    label: str
    prices: dict[CoreZone, float]
    constraints: list[BindingRow]
    alpha: float | None
    caps: list[CountryCap]
    notes: list[str]
    polish_upward_reserves: PolishReserves | None = None

class DayMetadata(Contract):
    """Versioned, token-free data for all interactions within a delivery day."""
    version: Literal[3] = 3
    day: date
    labels: list[str]
    zones: list[ZoneGeometry]
    elements: dict[str, ElementGeometry]
    price_range: Coordinates


class RegionalPriceDecision(Contract):
    """Private cutoff, source policy and chosen evidence for one regional price table."""
    day: date
    cutoff: AwareDatetime
    policy: str
    prices: list[PriceResult]


class DayBundle(DayMetadata):
    """Producer-side complete day; browser delivery uses separate interval objects."""
    awaiting_polish_price: SkipJsonSchema[bool] = Field(default=False, exclude=True)
    price_decision: SkipJsonSchema[RegionalPriceDecision | None] = Field(default=None, exclude=True)
    intervals: list[MarketInterval]


class DayManifest(Contract):
    """Atomic pointer to a complete immutable generation of a prepared day."""
    version: Literal[3] = 3
    day: date
    generation: str = Field(pattern=r'^[0-9a-f]{24}$')

    @field_validator('day', mode='before')
    @classmethod
    def validate_wire_date(cls, value: object, info: ValidationInfo) -> object:
        # The browser compares this string to the requested ISO date verbatim.
        if info.mode != 'json':
            return value
        if not isinstance(value, str):
            raise ValueError('Manifest day must be an ISO calendar date (YYYY-MM-DD)')
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError('Manifest day must be an ISO calendar date (YYYY-MM-DD)')
        return parsed
