"""Construct unscored forecast rows for delivery intervals."""
from datetime import date

from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.inference.contracts import Predictions
from forecasts.model.contracts import DayForecast
from forecasts.model.tables import Features


def prediction_table(rows: DataFrame[Features], forecast: DayForecast, fold: date,
                      config: RunConfig) -> DataFrame[Predictions]:
    """Attach ordered forecasts and fit diagnostics to the delivery quarters."""
    metadata = [name for name in rows.columns if name.endswith(("_missing", "_unavailable"))]
    result = rows.select("delivery_utc", "delivery_date").with_columns(
        pl.lit(forecast.selected_model).alias("selected_model"),
        pl.lit(forecast.fallback_reason).alias("fallback_reason"), pl.lit(fold).alias("fold"))
    result = result.hstack(rows.select(metadata))
    for name, quantiles in forecast.ordered.items():
        result = result.with_columns([pl.Series(f"{name}_q{q}", quantiles[:, j])
                                      for j, q in enumerate(config.quantiles)])
    for name, quantiles in forecast.raw.items():
        result = result.with_columns([pl.Series(f"{name}_raw_q{q}", quantiles[:, j])
                                      for j, q in enumerate(config.quantiles)])
    return Predictions.validate(result)
