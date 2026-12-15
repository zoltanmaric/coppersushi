"""Resolve a three-day EPEX replay by zone and delivery day."""
from typing import TypeVar, TypedDict

import pandera.polars as pa
import polars as pl
from pandera.typing.polars import DataFrame

from coppersushi.pipelines.market_data.edition_models import UtcColumn
from coppersushi.pipelines.market_data.epex_curves import CurvePoints

KEY = ["delivery_date", "zone"]
Model = TypeVar("Model", bound=pa.DataFrameModel)


def frame(model: type[Model], rows: list[tuple]) -> DataFrame[Model]:
    schema = {name: dtype.type for name, dtype in model.to_schema().dtypes.items()}
    return model.validate(pl.DataFrame(rows, schema=schema, orient="row"))


class Requests(pa.DataFrameModel):
    """One expected delivery date and bidding zone."""

    delivery_date: pl.Date
    zone: str

    class Config:
        unique = KEY
        strict = True


class Attempts(Requests):
    """One archived HTTP attempt for a request."""

    attempt: pl.UInt32
    received_at: UtcColumn
    http_status: pl.UInt16
    file: str
    sha256: str

    class Config:
        unique = [*KEY, "attempt"]


class Results(Requests):
    """One validation result, including empty or malformed responses."""

    attempt: pl.UInt32
    received_at: UtcColumn
    capture_sha256: str
    source_updated_at: UtcColumn = pa.Field(nullable=True)
    revision_sha256: str = pa.Field(nullable=True)
    points: pl.UInt32
    error: str = pa.Field(nullable=True)

    class Config:
        unique = [*KEY, "attempt"]


class Revisions(Requests):
    """Last known curve revision for a zone and day."""

    previous_revision: str


class Gaps(Requests):
    """The latest failure for each outstanding request."""

    attempts: pl.UInt32
    reason: str


class Resolved(TypedDict):
    selected: DataFrame[Results]
    gaps: DataFrame[Gaps]


class SilverCaptures(Results):
    """One usable response per requested date and zone, with revision status."""

    change: str = pa.Field(isin=["new", "changed", "unchanged"])
    previous_revision: str = pa.Field(nullable=True)

    class Config:
        unique = KEY


def initial_polls(receipts: DataFrame[Attempts]) -> DataFrame[Attempts]:
    return Attempts.validate(receipts.filter(pl.col("attempt") == 1))


def retry_incomplete(receipts: DataFrame[Attempts], initial: DataFrame[Results]) -> DataFrame[Attempts]:
    failed = initial.filter(pl.col("error").is_not_null())
    return Attempts.validate(receipts.filter(pl.col("attempt") > 1).join(failed, on=KEY, how="semi"))


def resolve_attempts(requests: DataFrame[Requests], initial: DataFrame[Results],
                     retries: DataFrame[Results]) -> Resolved:
    outcomes = pl.concat([initial, retries]).sort("attempt")
    selected = outcomes.filter(pl.col("error").is_null()).unique(KEY, keep="first").sort(KEY)
    missing = requests.join(selected, on=KEY, how="anti")
    failures = outcomes.group_by(KEY).agg(
        pl.len().alias("attempts"), pl.col("error").last().alias("reason")
    )
    gaps = missing.join(failures, on=KEY, how="left").with_columns(
        pl.col("attempts").fill_null(0), pl.col("reason").fill_null("No bronze receipt")
    ).sort(KEY)
    return {"selected": Results.validate(selected), "gaps": Gaps.validate(gaps)}


def compare_revisions(selected: DataFrame[Results], prior: DataFrame[Revisions]) -> DataFrame[SilverCaptures]:
    comparison = selected.join(prior, on=KEY, how="left", validate="1:1").with_columns(
        pl.when(pl.col("previous_revision").is_null()).then(pl.lit("new"))
        .when(pl.col("previous_revision") == pl.col("revision_sha256")).then(pl.lit("unchanged"))
        .otherwise(pl.lit("changed")).alias("change")
    )
    return SilverCaptures.validate(comparison.sort("attempt", descending=True).select(
        *KEY, "change", "attempt", "points", "source_updated_at", "received_at",
        "revision_sha256", "previous_revision", "capture_sha256", "error"
    ))


def publish_points(initial: DataFrame[CurvePoints], retries: DataFrame[CurvePoints],
                   captures: DataFrame[SilverCaptures]) -> DataFrame[CurvePoints]:
    """Publish one ordered series per selected revision, even on a repeated poll."""
    points = pl.concat([initial, retries]).join(captures, on="revision_sha256", how="semi")
    if points.height != captures["points"].sum():
        points = points.unique(["revision_sha256", "side", "interval", "source_order"], maintain_order=True)
    if points.height != captures["points"].sum():
        raise ValueError("Selected curve point counts disagree with the capture records")
    return CurvePoints.validate(points)
