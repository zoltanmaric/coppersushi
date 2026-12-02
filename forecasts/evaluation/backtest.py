"""Attribute each forecast quarter to the fitted model that served its delivery day."""
from collections.abc import Mapping
from datetime import date

from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.contracts import Predictions
from forecasts.model.contracts import Predictor, Reference
from forecasts.model.prediction import predict_day
from forecasts.model.tables import Features


def predict_delivery_day_prices(rows: DataFrame[Features], models: Mapping[str, Predictor], reference: Reference,
                              fit_date: date, model_version_id: str, config: RunConfig) -> DataFrame[Predictions]:
    """Forecast each quarter of one delivery day and record the fit that served it."""
    forecast = predict_day(rows, models, reference, config)
    metadata = [name for name in rows.columns if name.endswith(("_missing", "_unavailable"))]
    result = rows.select("delivery_utc", "delivery_date").with_columns(
        pl.lit(forecast.selected_model).alias("selected_model"),
        pl.lit(forecast.fallback_reason).alias("fallback_reason"), pl.lit(fit_date).alias("fold"),
        pl.lit(model_version_id).alias("model_version_id"))
    result = result.hstack(rows.select(metadata))
    for name, quantiles in forecast.ordered.items():
        result = result.with_columns([pl.Series(f"{name}_q{q}", quantiles[:, j])
                                      for j, q in enumerate(config.quantiles)])
    for name, quantiles in forecast.raw.items():
        result = result.with_columns([pl.Series(f"{name}_raw_q{q}", quantiles[:, j])
                                      for j, q in enumerate(config.quantiles)])
    return Predictions.validate(result)
