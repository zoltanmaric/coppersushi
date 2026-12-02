"""Train or reload the monthly fit used by historical evaluation."""
from datetime import date
import json
from pathlib import Path
from typing import cast

from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.inputs.selection import PriceSource
from forecasts.model.contracts import FitResult, Predictor
from forecasts.model.operations import execute
from forecasts.model.reference import calibrate_seasonal_reference
from forecasts.model.tables import Features, TrainingRows
from forecasts.model.window import TrainingWindow
from forecasts.training.fit import (TrainedFit, build_training_examples, read_model_files, save_models,
                                    select_price_actuals_at_cutoff, train_model_version)


def train_model(reader: PriceSource, features: DataFrame[Features], window: TrainingWindow,
              config: RunConfig, directory: Path,
              restore_models: Path | None = None) -> FitResult:
    """Fit and save models using labels eligible at the window's cutoff.

    Require complete eligible price labels and inputs before fitting. Reproduction
    loads the fixed models and recalibrates the reference from eligible history.
    """
    if restore_models is None:
        fitted = cast(TrainedFit, execute(train_model_version(), prices=reader, day_ahead_features=features,
                                            training_window=window, forecast_run_config=config))
        save_models(directory, fitted.models)
        models: dict[str, Predictor] = dict(fitted.models)
        reference, training_count = fitted.reference, fitted.training_rows
    else:
        labels = select_price_actuals_at_cutoff(reader, window)
        training = build_training_examples(labels, features, window)
        reference = calibrate_seasonal_reference(reader, training, labels, config)
        training_count = len(training)
        models = dict(read_model_files(restore_models, config.features.keys()))
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "failures.json").write_text("{}")
    (directory / "reference.json").write_text(json.dumps(reference, sort_keys=True))
    return FitResult(models, reference, training_count, {})


def select_training_data(reader: PriceSource, features: DataFrame[Features],
                         fit_day: date, start: date) -> DataFrame[TrainingRows]:
    window = TrainingWindow(start=start, end_exclusive=fit_day)
    return build_training_examples(select_price_actuals_at_cutoff(reader, window), features, window)
