"""Fit the historical month and issue its selected delivery day."""
from dataclasses import asdict
from datetime import date

from catboost import CatBoostRegressor
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.model.contracts import Reference
from forecasts.model.features import build_features, feature_matrix
from forecasts.model.prediction import predict_day
from forecasts.model.reference import fit_reference
from forecasts.model.tables import Features
from forecasts.model.training import select_training_data


def training_examples(snapshot: pl.DataFrame, delivery_date: str, settings: Report) -> pl.DataFrame:
    """Pair historical features at their own issue times with labels eligible at monthly fit."""
    config = RunConfig.from_dict(settings)
    day = date.fromisoformat(delivery_date)
    if not config.evaluation_start <= day < config.end_exclusive:
        raise ValueError(f'{day} is outside the configured evaluation period')
    fit_day = day.replace(day=1)
    reader = InputReader({'prices': snapshot.to_arrow()})
    rows = build_features(reader, config.train_start, fit_day, complete_from=config.train_start)
    training = select_training_data(reader, rows, fit_day, config.train_start)
    return training.rows.with_columns(pl.Series('target', training.targets)).select(
        'delivery_utc', 'target', pl.exclude('delivery_utc', 'target'))


def train_catboost(training: pl.DataFrame, settings: Report) -> CatBoostRegressor:
    """Fit the five price quantiles using all paired examples in chronological order."""
    config = RunConfig.from_dict(settings)
    matrix = feature_matrix(training, config.features[config.model_method])
    model = CatBoostRegressor(**asdict(config.catboost))
    model.fit(matrix, training['target'].to_numpy())
    return model


def calibrate_reference(snapshot: pl.DataFrame, training: pl.DataFrame,
                        delivery_date: str, settings: Report) -> Reference:
    """Fit the seasonal error offsets on the same historical rows as CatBoost."""
    return fit_reference(InputReader({'prices': snapshot.to_arrow()}), training.drop('target'),
                         training['target'].to_numpy(), date.fromisoformat(delivery_date).replace(day=1),
                         RunConfig.from_dict(settings))


def forecast_quarters(features: DataFrame[Features], model: CatBoostRegressor,
                      reference: Reference, settings: Report) -> pl.DataFrame:
    """Issue ordered model and seasonal quantiles for each keyed delivery quarter."""
    config = RunConfig.from_dict(settings)
    forecast = predict_day(Features.validate(features), {config.model_method: model}, reference, config)
    result = features.select('delivery_utc', 'delivery_date')
    for name, values in forecast.ordered.items():
        result = result.with_columns(pl.Series(f'{name}_q{q}', values[:, i])
                                     for i, q in enumerate(config.quantiles))
    return result
