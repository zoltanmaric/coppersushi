"""Evidence from a single publisher request for one delivery day."""
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal, get_args
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

TransportFailure = Literal["upstream_read_timeout"]
Publisher = Literal["entsoe", "electricity_maps", "smard", "jao", "epex"]
AuctionZone = Literal["AT", "BE", "CZ", "DE-LU", "FR", "HR", "HU", "NL", "PL", "RO", "SI", "SK"]
EpexZone = Literal["AT", "BE", "DE-LU", "DK1", "DK2", "EE", "FI", "FR", "LT", "LV", "NL",
                   "NO1", "NO2", "NO3", "NO4", "NO5", "PL", "SE1", "SE2", "SE3", "SE4"]
MarketZone = AuctionZone | EpexZone
MarketDataset = Literal["day_ahead_auction_prices", "day_ahead_border_spreads", "day_ahead_auction_curves"]


def publisher_dataset(publisher: Publisher) -> MarketDataset:
    """Identify the single SDAC product collected from this publisher."""
    if publisher == "jao":
        return "day_ahead_border_spreads"
    if publisher == "epex":
        return "day_ahead_auction_curves"
    return "day_ahead_auction_prices"


class Poll(BaseModel):
    """Identity and scope fixed before issuing a market request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attempt_id: UUID
    publisher: Publisher
    zone: MarketZone | Literal["CORE"]
    dataset: MarketDataset
    delivery_day: date

    @model_validator(mode="after")
    def check_scope(self) -> "Poll":
        """Reject a valid market scope used with the wrong publisher or product."""
        if self.dataset != publisher_dataset(self.publisher):
            raise ValueError(f"{self.publisher} requires {publisher_dataset(self.publisher)}")
        if self.publisher == "jao":
            if self.zone != "CORE":
                raise ValueError("JAO polls require the Core border spread dataset")
        elif self.publisher == "epex":
            if self.zone not in get_args(EpexZone):
                raise ValueError(f"Unknown EPEX SDAC zone {self.zone}")
        elif self.zone not in get_args(AuctionZone):
            raise ValueError("Price polls require a single bidding zone")
        elif self.publisher == "smard" and self.zone != "DE-LU":
            raise ValueError("SMARD feed 4169 represents DE-LU")
        return self


class ResponseReceipt(Poll):
    """Receipt for a complete HTTP response, including an empty or error response."""

    kind: Literal["response"]
    received_at: AwareDatetime
    http_status: Annotated[int, Field(ge=100, le=599)]
    request_url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    headers: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    body_sha256: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


@dataclass(frozen=True)
class StoredResponse:
    """The archived HTTP bytes and the receipt that identifies them."""

    receipt: ResponseReceipt
    body: bytes


class FailedAttempt(Poll):
    """A request ended without a complete body and may have returned HTTP headers."""

    kind: Literal["failure"]
    completed_at: AwareDatetime
    reason: Annotated[str, Field(min_length=1)]
    transport_failure: TransportFailure | None = Field(default=None, exclude_if=lambda value: value is None)
    http_status: Annotated[int, Field(ge=100, le=599)] | None = Field(default=None, exclude_if=lambda status: status is None)
    headers: dict[str, str] = Field(default_factory=dict, exclude_if=lambda headers: not headers)


Receipt = Annotated[ResponseReceipt | FailedAttempt, Field(discriminator="kind")]


class AttemptOutcome(Poll):
    """Index entry left by a completed collection and normalization attempt."""

    invocation_id: UUID | None = None
    selected_attempt_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    publisher_retry_at: AwareDatetime | None = None
    completed_at: AwareDatetime
    outcome: Literal["validated", "empty", "pending", "failed"]
    rows: Annotated[int, Field(ge=0)]
    diagnostic: str | None = None
    transport_failure: TransportFailure | None = Field(default=None, exclude_if=lambda value: value is None)
