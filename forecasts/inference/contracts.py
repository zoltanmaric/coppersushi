"""Unscored forecast rows shared by historical and issued forecasts."""
import pandera.polars as pa
import polars as pl

from forecasts.config import MODEL_METHOD, PRICE_MISSING_FIELDS, PRICE_UNAVAILABLE, QUANTILES
from forecasts.inputs.prices import UTC
from forecasts.model.version import PRICE_MODEL, SEASONAL_MODEL

FORECAST_METHODS = (MODEL_METHOD, "reference")


class Predictions(pa.DataFrameModel):
    """Forecast rows with five ordered quantiles per method and no outcomes."""
    delivery_utc: UTC = pa.Field(unique=True)
    delivery_date: pl.Date
    selected_model: str = pa.Field(isin=[*FORECAST_METHODS])
    fallback_reason: str
    fold: pl.Date

    class Config:
        strict = True

    @classmethod
    def to_schema(cls) -> pa.DataFrameSchema:
        """Declare every method/quantile column from the shared fixed contract."""
        flags = [*PRICE_MISSING_FIELDS, PRICE_UNAVAILABLE]
        columns = {name: pa.Column(int, checks=pa.Check.isin([0, 1])) for name in flags}
        for method in FORECAST_METHODS:
            columns.update({f"{method}_q{q}": pa.Column(float, checks=pa.Check(_finite)) for q in QUANTILES})
        columns.update({f"{MODEL_METHOD}_raw_q{q}": pa.Column(float, checks=pa.Check(_finite)) for q in QUANTILES})
        return super().to_schema().add_columns(columns)

    @pa.dataframe_check
    @classmethod
    def ordered_quantiles(cls, data: pa.PolarsData) -> pl.LazyFrame:
        """Keep raw crossings for diagnostics, but require ordered usable outputs."""
        return data.lazyframe.select(pl.all_horizontal([
            pl.col(f"{method}_q{a}") <= pl.col(f"{method}_q{b}")
            for method in FORECAST_METHODS for a, b in zip(QUANTILES, QUANTILES[1:])]))


class VersionedPredictions(Predictions):
    """Unscored rows attributed to a published model version."""
    selected_model: str = pa.Field(isin=[PRICE_MODEL, SEASONAL_MODEL])
    model_version_id: str = pa.Field(str_length={"min_value": 1})


def _finite(data: pa.PolarsData) -> pl.LazyFrame:
    return data.lazyframe.select(pl.col(data.key).is_finite())
