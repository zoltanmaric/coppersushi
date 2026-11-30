"""The result of a price-history lookup, with one row per requested quarter."""

import pandera.polars as pa
import polars as pl

from forecasts.inputs.schemas import UTC


class PriceSelections(pa.DataFrameModel):
    """Price revisions and missing quarters presented to one backtest consumer."""

    request_day: pl.Date
    cutoff_utc: UTC
    policy: str = pa.Field(isin=["historical", "receipt_required"])
    valid_utc: UTC
    end_utc: UTC
    version_id: str = pa.Field(nullable=True)
    raw_key: str = pa.Field(nullable=True)
    source_update_utc: UTC = pa.Field(nullable=True)
    retrieved_at_utc: UTC = pa.Field(nullable=True)
    timing_evidence: str = pa.Field(nullable=True, isin=["witnessed", "documented", "assumed", "unknown"])
    price_eur_mwh: float = pa.Field(nullable=True)
    missing_reason: str = pa.Field(nullable=True, isin=["no eligible revision", "selected value missing"])

    class Config:
        strict = True
        unique = ["request_day", "cutoff_utc", "policy", "valid_utc"]
