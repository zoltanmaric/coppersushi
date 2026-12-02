"""Construct unscored forecast rows for delivery intervals."""
from collections.abc import Mapping
from datetime import date

from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.inference.contracts import Predictions, VersionedPredictions
from forecasts.model.contracts import DayForecast, Predictor, Reference
from forecasts.model.prediction import predict_day
from forecasts.model.version import PRICE_MODEL, SEASONAL_MODEL
from forecasts.model.tables import Features


def predict_delivery_day_prices(rows: DataFrame[Features], models: Mapping[str, Predictor], reference: Reference,
                                fit_date: date, model_version_id: str, config: RunConfig) -> DataFrame[VersionedPredictions]:
    """Forecast each quarter of one delivery day and record the serving model version."""
    forecast = predict_day(rows, models, reference, config)
    result = prediction_table(rows, forecast, fit_date, config).with_columns(
        pl.col("selected_model").replace_strict({config.model_method: PRICE_MODEL, "reference": SEASONAL_MODEL}))
    result.insert_column(result.get_column_index("fold") + 1, pl.lit(model_version_id).alias("model_version_id"))
    return VersionedPredictions.validate(result)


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
