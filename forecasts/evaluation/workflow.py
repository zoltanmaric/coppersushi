"""Run the registered backtest and retain its evaluation outputs."""
import argparse
import json
from pathlib import Path
from typing import cast

from kedro.framework import project
from kedro.io import MemoryDataset
from kedro.runner import SequentialRunner

from forecasts.catalog import PROJECT, forecast_catalog
from forecasts.config import RunConfig
from forecasts.pipeline_names import PipelineName
from forecasts.run_directory import bind_run_config, bind_saved_model_evaluation
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.datasets import BacktestFeatureTable


def run_backtest(reader: InputReader | Path, config: RunConfig, output: Path) -> Report:
    """Train historical versions and seal the price revisions used by this run."""
    return _run(reader, config, output, restore_models=None)


def evaluate_model_versions(snapshot: Path, config: RunConfig, output: Path, *, restore_models: Path) -> Report:
    """Evaluate saved model versions against their verified source snapshot."""
    return _run(snapshot, config, output, restore_models=restore_models)


def evaluate(reader: InputReader, config: RunConfig, output: Path, restore_models: Path | None = None) -> Report:
    """Run a fresh backtest or replay the supplied revisions against their saved models."""
    return _run(reader, config, output, restore_models=restore_models)


def _run(source: InputReader | Path, config: RunConfig, output: Path, *, restore_models: Path | None) -> Report:
    if restore_models is None:
        bind_run_config(output, config)
        pipeline = PipelineName.BACKTEST
    else:
        bind_saved_model_evaluation(output, restore_models, config)
        pipeline = PipelineName.EVALUATE_MODEL_VERSIONS
    parameters: dict[str, str | None] = {"backtest_output": str(output.resolve()),
                                         "config_path": str((output / "config.json").resolve()),
                                         "restore_models": str(restore_models.resolve()) if restore_models else None}
    if isinstance(source, Path):
        parameters["snapshot_path"] = str(source.resolve())
    catalog = forecast_catalog(parameters)
    name = "stored_day_ahead_features" if restore_models else "backtest.day_ahead_features"
    features = catalog[name]
    assert isinstance(features, BacktestFeatureTable)
    features.expect_pipeline_features = restore_models is None
    if isinstance(source, InputReader):
        prices = source.price_snapshot
        features.reader_prices = prices
        catalog["verified_price_snapshot"] = MemoryDataset(data=prices, copy_mode="assign")
    catalog["params:backtest_output"] = MemoryDataset(data=output.resolve())
    if project.PACKAGE_NAME != "forecasts":
        project.configure_project("forecasts", preserve_logging=True)
    SequentialRunner().run(project.pipelines[pipeline], catalog)
    return cast(Report, catalog.load("evaluation_report"))


def main() -> None:
    """Evaluate a fixed local snapshot into a new output directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=PROJECT / "run-config.json")
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = RunConfig.from_dict(json.loads(args.config.read_text()))
    run_backtest(args.snapshot, config, args.output)
