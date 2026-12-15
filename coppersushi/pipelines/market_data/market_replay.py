"""Proposed publisher routing and edition index for the local market replay."""
from typing import get_args

import pandera.polars as pa
import polars as pl
from pandera.typing.polars import DataFrame

from coppersushi.pipelines.market_data.edition_models import UtcColumn
from coppersushi.pipelines.market_data.epex_curves import CurvePoints
from coppersushi.pipelines.market_data.epex_replay import KEY, SilverCaptures, frame
from coppersushi.pipelines.market_data.response_models import Poll, Publisher

CURVES = "day_ahead_auction_curves"


class PublisherProducts(pa.DataFrameModel):
    """One supported product per publisher in the proposed registry."""

    publisher: str = pa.Field(unique=True, isin=[*get_args(Publisher), "epex"])
    dataset: str = pa.Field(isin=[*get_args(Poll.model_fields["dataset"].annotation), CURVES])


class MarketEditions(PublisherProducts):
    """One successful publisher receipt linked to its normalized product revision."""

    publisher: str
    delivery_date: pl.Date
    zone: str
    received_at: UtcColumn
    capture_sha256: str
    revision_sha256: str
    rows: pl.UInt32

    class Config:
        strict = True
        unique = ["publisher", "dataset", *KEY, "capture_sha256"]


def publisher_products() -> DataFrame[PublisherProducts]:
    """Mirror the price and spread routes and add the proposed curve publisher."""
    return frame(PublisherProducts, [
        ("entsoe", "day_ahead_auction_prices"),
        ("electricity_maps", "day_ahead_auction_prices"),
        ("smard", "day_ahead_auction_prices"),
        ("jao", "day_ahead_border_spreads"),
        ("epex", CURVES),
    ])


def curve_route(products: DataFrame[PublisherProducts]) -> DataFrame[PublisherProducts]:
    """Only the EPEX archive is available for this replay."""
    route = PublisherProducts.validate(products).filter(pl.col("publisher") == "epex")
    if route.height != 1 or route.item(0, "dataset") != CURVES:
        raise ValueError("Expected one EPEX auction curve feed")
    return route


def index_market_editions(route: DataFrame[PublisherProducts], captures: DataFrame[SilverCaptures],
                          points: DataFrame[CurvePoints]) -> DataFrame[MarketEditions]:
    """Verify each edition against the materialized rows before indexing it."""
    counts = points.group_by("revision_sha256", "zone").len(name="rows")
    editions = captures.join(counts, on=["revision_sha256", "zone"], how="full", coalesce=True, validate="1:1")
    mismatch = editions.filter(~pl.col("rows").eq_missing(pl.col("points")))
    if mismatch.height:
        raise ValueError(f"Incorrect edition counts for {mismatch.select(*KEY, 'revision_sha256').rows()}")
    return MarketEditions.validate(route.join(editions, how="cross").select(
        "publisher", "dataset", *KEY, "received_at", "capture_sha256", "revision_sha256", "rows"
    ))
