"""Expand the training window monthly; predict every day with that month's fit."""
from collections import Counter
from itertools import groupby
from datetime import date, timedelta
from pathlib import Path
from typing import cast

from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.contracts import BacktestPredictions, Predictions
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.model.window import required_training_window
from forecasts.model.contracts import DayForecast
from forecasts.model.coverage import require_static_features
from forecasts.model.prediction import predict_day
from forecasts.model.tables import Features
from forecasts.model.training import train_model


def forecast_delivery_days(reader: InputReader, features: DataFrame[Features], config: RunConfig,
                    output: Path, restore_models: Path | None = None) -> BacktestPredictions:
    """Fit each monthly window, then predict its days without joining scoring truth.

    Features were frozen at each day's own issue cutoff. Each successive fit
    adds eligible past labels. Save models by the first delivery date of their
    window; return fixed predictions and diagnostics for later scoring.
    """
    evaluation = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= config.evaluation_start) & (pl.col("delivery_date") < config.end_exclusive)
    ))
    require_static_features(evaluation, config.evaluation_start, config.end_exclusive)
    by_day = {key[0]: cast(DataFrame[Features], daily)
              for key, daily in evaluation.partition_by("delivery_date", as_dict=True, maintain_order=True).items()}
    predictions: list[pl.DataFrame] = []
    folds: list[Report] = []
    crossings: Counter[str] = Counter()
    for window, grouped_days in groupby(sorted(by_day), key=lambda day: required_training_window(day, config.train_start)):
        days = list(grouped_days)
        fold = window.end_exclusive
        stop = days[-1] + timedelta(days=1)
        print(f"Fitting fold {fold} -> {stop}", flush=True)
        fitted = train_model(reader, features, window, config, output / "models" / fold.isoformat(),
                           restore_models / fold.isoformat() if restore_models else None)
        folds.append({"first_delivery_day": fold.isoformat(), "end_exclusive": stop.isoformat(),
                      "fit_cutoff": window.label_cutoff_utc.isoformat(), "training_rows": fitted.training_rows,
                      "reference": fitted.reference, "fit_failures": fitted.failures})
        for day in days:
            rows = by_day[day]
            forecast = predict_day(rows, fitted.models, fitted.reference, config)
            predictions.append(prediction_table(rows, forecast, fold, config))
            crossings.update(forecast.crossings)
    return BacktestPredictions(Predictions.validate(pl.concat(predictions)), folds, [], dict(crossings))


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
