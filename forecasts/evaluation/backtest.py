"""Expand the training window monthly; predict every day with that month's fit."""
from collections import Counter
from dataclasses import dataclass
import shutil
from itertools import groupby
from datetime import date, timedelta
from pathlib import Path
from typing import TypedDict, cast
from pydantic import TypeAdapter

from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.contracts import Predictions
from forecasts.inputs.prices import PriceVersions
from forecasts.inputs.snapshot import canonical
from forecasts.provenance import digest
from forecasts.model.window import required_training_window
from forecasts.model.contracts import DayForecast, Reference
from forecasts.model.coverage import require_static_features
from forecasts.model.prediction import predict_day
from forecasts.model.tables import Features
from forecasts.model.training import load_models, train_model


@dataclass(frozen=True)
class BacktestArtifacts:
    """Destination for the run and optional source of preserved model files."""
    output: Path
    restore_models: Path | None


class FitRecord(TypedDict):
    """Serialized metadata and artifact fingerprints for one scheduled fit."""
    first_delivery_day: str
    end_exclusive: str
    fit_cutoff: str
    training_rows: int
    reference: Reference
    fit_failures: dict[str, str]
    files_sha256: dict[str, str]


class ForecastPeriod(TypedDict):
    evaluation_predictions: DataFrame[Predictions]
    raw_crossings: dict[str, int]


def fit_scheduled_models(prices: DataFrame[PriceVersions], features: DataFrame[Features], config: RunConfig,
                         artifacts: BacktestArtifacts) -> list[FitRecord]:
    """Publish one fit for each training cutoff serving the requested delivery dates."""
    artifacts.output.mkdir(parents=True, exist_ok=True)
    (artifacts.output / "config.json").write_bytes(canonical(config.to_dict()))
    days = (config.evaluation_start + timedelta(days=i) for i in range((config.end_exclusive - config.evaluation_start).days))
    fits: list[FitRecord] = []
    for window, grouped in groupby(days, key=lambda day: required_training_window(day, config.train_start)):
        stop = max(grouped) + timedelta(days=1)
        fold = window.end_exclusive.isoformat()
        print(f"Fitting fold {fold} -> {stop}", flush=True)
        directory = artifacts.output / "models" / fold
        source = artifacts.restore_models / fold if artifacts.restore_models is not None else None
        fitted = train_model(prices, features, window, config, directory, source)
        files = ["reference.json", "failures.json", *(f"{name}.cbm" for name in config.features)]
        if source is not None and source.resolve() != directory.resolve():
            for name in config.features:
                shutil.copyfile(source / f"{name}.cbm", directory / f"{name}.cbm")
        fits.append(FitRecord(first_delivery_day=fold, end_exclusive=stop.isoformat(),
                              fit_cutoff=window.label_cutoff_utc.isoformat(), training_rows=fitted.training_rows,
                              reference=fitted.reference, fit_failures=fitted.failures,
                              files_sha256={name: digest(directory / name) for name in files}))
    return fits


def forecast_delivery_days(fits: list[FitRecord], features: DataFrame[Features], config: RunConfig,
                           artifacts: BacktestArtifacts) -> ForecastPeriod:
    """Reload each scheduled fit once and forecast all of its requested delivery days."""
    evaluation = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= config.evaluation_start) & (pl.col("delivery_date") < config.end_exclusive)
    ))
    require_static_features(evaluation, config.evaluation_start, config.end_exclusive)
    by_day = {key[0]: cast(DataFrame[Features], daily)
              for key, daily in evaluation.partition_by("delivery_date", as_dict=True, maintain_order=True).items()}
    predictions: list[pl.DataFrame] = []
    crossings: Counter[str] = Counter()
    for fit in fits:
        fold = date.fromisoformat(fit["first_delivery_day"])
        directory = artifacts.output / "models" / fold.isoformat()
        for filename, expected in fit["files_sha256"].items():
            if digest(directory / filename) != expected:
                raise ValueError(f"Fit {fold} artifact checksum mismatch: {filename}")
        models = load_models(directory, config)
        reference = TypeAdapter(Reference).validate_json((directory / "reference.json").read_bytes())
        day, stop = max(fold, config.evaluation_start), date.fromisoformat(fit["end_exclusive"])
        while day < stop:
            rows = by_day[day]
            forecast = predict_day(rows, models, reference, config)
            predictions.append(prediction_table(rows, forecast, fold, config))
            crossings.update(forecast.crossings)
            day += timedelta(days=1)
    return ForecastPeriod(evaluation_predictions=Predictions.validate(pl.concat(predictions)), raw_crossings=dict(crossings))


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
