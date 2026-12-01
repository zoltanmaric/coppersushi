"""Fit the prices and calendar model and benchmark for a single month."""
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, dataclass
from datetime import date
from functools import cache
import json
from pathlib import Path
from typing import Annotated, cast

from catboost import CatBoostError, CatBoostRegressor
from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl
from pydantic import StringConstraints, TypeAdapter

from forecasts.config import RunConfig
from forecasts.inputs.selection import PriceSource
from forecasts.inputs.prices import PriceHistory, PriceVersions
from forecasts.market import require_quarters
from forecasts.model.contracts import FittedMonth, Predictor, Reference
from forecasts.model.coverage import require_static_features
from forecasts.model.features import build_features_for_delivery_days, feature_matrix
from forecasts.model.window import TrainingWindow
from forecasts.model.labels import select_labels
from forecasts.model.operations import execute, table_node
from forecasts.model.reference import fit_reference
from forecasts.model.tables import Features, TrainingRows


_FAILURES = TypeAdapter(dict[str, Annotated[str, StringConstraints(pattern=r"\S")]])


@dataclass
class MonthlyFit:
    """A model and its calibrated reference trained together under one config."""
    models: dict[str, CatBoostRegressor]
    reference: Reference
    window: TrainingWindow
    config: RunConfig


@dataclass
class TrainedMonth(MonthlyFit):
    training_rows: int


def build_training_window_features(reader: PriceSource, window: TrainingWindow) -> DataFrame[Features]:
    return build_features_for_delivery_days(reader, window.start, window.end_exclusive, complete_from=window.start)


def training_window_labels(prices: PriceSource, window: TrainingWindow) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    return select_labels(prices, window.end_exclusive, window.label_cutoff_utc)


def trained_month(models: dict[str, CatBoostRegressor], reference: Reference, window: TrainingWindow,
                  config: RunConfig, rows: DataFrame[TrainingRows]) -> TrainedMonth:
    return TrainedMonth(models, reference, window, config, len(rows))


@cache
def monthly_training() -> Pipeline:
    return Pipeline([
        table_node(training_window_labels, ["prices", "training_window"], "fit_labels"),
        table_node(pair_training_labels, ["fit_labels", "training_window_features", "training_window"], "training_rows"),
        Node(fit_models, ["training_rows", "forecast_run_config", "training_window"], "monthly_models"),
        Node(fit_reference, ["prices", "training_rows", "fit_labels", "forecast_run_config"], "seasonal_reference"),
        Node(trained_month, ["monthly_models", "seasonal_reference", "training_window", "forecast_run_config", "training_rows"], "monthly_fit"),
    ])


def fit_month(reader: PriceSource, features: DataFrame[Features], fit_day: date,
              config: RunConfig, directory: Path,
              restore_models: Path | None = None) -> FittedMonth:
    """Fit and save a month's models using labels eligible at its first issue.

    Require complete eligible price labels and inputs before fitting. Reproduction
    loads the fixed models and recalibrates the reference from eligible history.
    """
    window = TrainingWindow(start=config.train_start, end_exclusive=fit_day)
    if restore_models is None:
        fitted = cast(TrainedMonth, execute(monthly_training(), prices=reader, training_window_features=features,
                                            training_window=window, forecast_run_config=config))
        save_models(directory, fitted.models)
        models: dict[str, Predictor] = dict(fitted.models)
        reference, training_count = fitted.reference, fitted.training_rows
    else:
        labels = training_window_labels(reader, window)
        training = pair_training_labels(labels, features, window)
        reference = fit_reference(reader, training, labels, config)
        training_count = len(training)
        models = load_models(restore_models, config)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "failures.json").write_text("{}")
    (directory / "reference.json").write_text(json.dumps(reference, sort_keys=True))
    return FittedMonth(models, reference, training_count, {})


def select_training_data(reader: PriceSource, features: DataFrame[Features],
                         fit_day: date, start: date) -> DataFrame[TrainingRows]:
    window = TrainingWindow(start=start, end_exclusive=fit_day)
    return pair_training_labels(training_window_labels(reader, window), features, window)


def pair_training_labels(fit_labels: DataFrame[PriceVersions] | DataFrame[PriceHistory], features: DataFrame[Features],
                         window: TrainingWindow) -> DataFrame[TrainingRows]:
    """Pair earlier features with label versions eligible at this fit's cutoff.

    Feature rows retain their own historical cutoffs. Scoring truth is never
    used here. Require eligible labels on the entire training grid.
    """
    start, fit_day = window.start, window.end_exclusive
    labels = dict(fit_labels.select("valid_utc", "price_eur_mwh").iter_rows())
    training_rows = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= start) & (pl.col("delivery_date") < fit_day)
    ))
    require_static_features(training_rows, start, fit_day)
    require_quarters((timestamp for timestamp in training_rows["delivery_utc"] if labels.get(timestamp) is not None),
                     start, fit_day, f"Eligible SMARD training labels at {window.label_cutoff_utc.isoformat()} for fit {fit_day}")
    target = pl.Series("target", [labels[timestamp] for timestamp in training_rows["delivery_utc"]], dtype=pl.Float64)
    return TrainingRows.validate(training_rows.with_columns(target))


def load_models(source: Path, config: RunConfig, *,
                verify_model: Callable[[Path], None] | None = None) -> dict[str, Predictor]:
    """Load all saved models and reject earlier fits that recorded failures."""
    return dict(read_model_files(source, config.features.keys(), verify_model=verify_model))


def save_models(directory: Path, models: Mapping[str, CatBoostRegressor]) -> None:
    """Persist a successful fit in the forecast's native CatBoost format."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, model in models.items():
        model.save_model(str(directory / f"{name}.cbm"))
    (directory / "failures.json").write_text("{}")


def read_model_files(source: Path, names: Collection[str], *,
                     verify_model: Callable[[Path], None] | None = None) -> dict[str, CatBoostRegressor]:
    """Reload the requested native models after checking fit status."""
    failures = _FAILURES.validate_json((source / "failures.json").read_bytes(), strict=True)
    unknown = failures.keys() - set(names)
    if unknown:
        raise ValueError(f"Saved model failures name unknown feature sets: {', '.join(sorted(unknown))}")
    if failures:
        detail = "; ".join(f"{name}: {message}" for name, message in sorted(failures.items()))
        raise ValueError(f"Failed model fits recorded in {source / 'failures.json'}: {detail}")
    model_paths = {name: source / f"{name}.cbm" for name in names}
    if verify_model is not None:
        for path in model_paths.values():
            verify_model(path)
    return {name: CatBoostRegressor().load_model(str(path)) for name, path in model_paths.items()}


def fit_models(rows: DataFrame[TrainingRows], config: RunConfig,
               window: TrainingWindow) -> dict[str, CatBoostRegressor]:
    """Fit the configured models to the eligible, paired training rows."""
    models = {}
    for name, fields in config.features.items():
        model = CatBoostRegressor(**asdict(config.catboost))
        try:
            model.fit(feature_matrix(rows, fields), rows["target"].to_numpy())
        except (CatBoostError, ValueError) as error:
            raise ValueError(f"{name} CatBoost fit failed for {window.end_exclusive}: {error}") from error
        models[name] = model
    return models
