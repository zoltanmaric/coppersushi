"""Fit the prices and calendar model and benchmark for a single month."""
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict, dataclass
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
from forecasts.model.contracts import Reference
from forecasts.model.coverage import require_static_features
from forecasts.model.features import feature_matrix
from forecasts.model.window import TrainingWindow
from forecasts.model.labels import select_labels
from forecasts.model.operations import table_node
from forecasts.model.reference import calibrate_seasonal_reference
from forecasts.model.tables import Features, TrainingRows


_FAILURES = TypeAdapter(dict[str, Annotated[str, StringConstraints(pattern=r"\S")]])


@dataclass
class ModelFit:
    """A model and its calibrated reference trained together under one config."""
    models: dict[str, CatBoostRegressor]
    reference: Reference
    window: TrainingWindow
    config: RunConfig


@dataclass
class TrainedFit(ModelFit):
    training_rows: int


@dataclass
class PublishedFit(ModelFit):
    """A monthly fit reloaded from an immutable bundle."""
    model_version_id: str


def select_price_actuals_at_cutoff(prices: PriceSource, window: TrainingWindow) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    return select_labels(prices, window.end_exclusive, window.label_cutoff_utc)


def assemble_model_version(models: dict[str, CatBoostRegressor], reference: Reference, window: TrainingWindow,
                           config: RunConfig, rows: DataFrame[TrainingRows]) -> TrainedFit:
    return TrainedFit(models, reference, window, config, len(rows))


@cache
def train_model_version() -> Pipeline:
    actuals, examples = "training_price_actuals", "training_examples"
    config, window = "forecast_run_config", "training_window"
    return Pipeline([
        table_node(select_price_actuals_at_cutoff, ["prices", window], actuals),
        table_node(build_training_examples, [actuals, "day_ahead_features", window], examples),
        Node(train_price_models, [examples, config, window], "price_models"),
        Node(calibrate_seasonal_reference, ["prices", examples, actuals, config], "seasonal_reference"),
        Node(assemble_model_version, ["price_models", "seasonal_reference", window, config, examples], "published_model_version"),
    ])


def build_training_examples(actuals: DataFrame[PriceVersions] | DataFrame[PriceHistory], features: DataFrame[Features],
                            window: TrainingWindow) -> DataFrame[TrainingRows]:
    """Pair historical features with price actuals eligible at the training cutoff."""
    start, fit_day = window.start, window.end_exclusive
    price_by_interval = dict(actuals.select("valid_utc", "price_eur_mwh").iter_rows())
    training_rows = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= start) & (pl.col("delivery_date") < fit_day)
    ))
    require_static_features(training_rows, start, fit_day)
    require_quarters((timestamp for timestamp in training_rows["delivery_utc"] if price_by_interval.get(timestamp) is not None),
                     start, fit_day, f"Eligible SMARD training labels at {window.label_cutoff_utc.isoformat()} for fit {fit_day}")
    target = pl.Series("target", [price_by_interval[timestamp] for timestamp in training_rows["delivery_utc"]], dtype=pl.Float64)
    return TrainingRows.validate(training_rows.with_columns(target))


def save_fit_files(directory: Path, fit: ModelFit) -> None:
    """Write the native models and reference consumed by operational inference."""
    save_models(directory, fit.models)
    (directory / "reference.json").write_text(json.dumps(fit.reference, sort_keys=True))


def model_artifact_names(config: RunConfig) -> tuple[str, ...]:
    """Name the native models, reference and fit status of a published fit."""
    return ("failures.json", "reference.json", *(f"{name}.cbm" for name in config.features))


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


def train_price_models(rows: DataFrame[TrainingRows], config: RunConfig,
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
