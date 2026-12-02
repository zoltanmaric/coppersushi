"""Unscored backtest outputs and the corresponding scoring results."""
from dataclasses import dataclass

import pandera.polars as pa
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.inference.contracts import Predictions, VersionedPredictions
from forecasts.inputs.input_types import Report


class ScoredPredictions(Predictions):
    """Forecasts joined to nullable realised outcomes, including missing truth."""
    target: float = pa.Field(nullable=True)
    target_missing: int = pa.Field(isin=[0, 1])

    @pa.dataframe_check
    @classmethod
    def valid_truth(cls, data: pa.PolarsData) -> pl.LazyFrame:
        """Missing flags must match truth; observed outcomes must be finite."""
        return data.lazyframe.select(
            (pl.col("target_missing") == pl.col("target").is_null().cast(pl.Int64))
            & (pl.col("target").is_null() | pl.col("target").is_finite()))


@dataclass
class BacktestPredictions:
    """Fixed predictions and fit diagnostics, before joining realised prices."""
    rows: DataFrame[Predictions]
    folds: list[Report]
    failures: list[Report]
    crossing_rows: dict[str, int]


@dataclass
class EvaluationResult:
    """Predictions joined with scoring truth, plus aggregate comparisons."""
    rows: DataFrame[ScoredPredictions]
    report: Report


class ForecastsWithActuals(VersionedPredictions, ScoredPredictions):
    """Version-attributed forecasts joined to realised outcomes."""
