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
from forecasts.inputs.snapshot import read_local


def run_backtest(reader: InputReader, config: RunConfig, output: Path) -> Report:
    """Train historical model versions and evaluate their forecasts."""
    bind_run_config(output, config)
    return _run(PipelineName.BACKTEST, reader, config, output, restore_models=None)


def evaluate_model_versions(reader: InputReader, config: RunConfig, output: Path, *, restore_models: Path) -> Report:
    """Evaluate saved model versions using the features from their source run."""
    bind_saved_model_evaluation(output, restore_models, config)
    return _run(PipelineName.EVALUATE_MODEL_VERSIONS, reader, config, output, restore_models=restore_models)


def evaluate(reader: InputReader, config: RunConfig, output: Path, restore_models: Path | None = None) -> Report:
    """Run a fresh backtest or evaluate the supplied saved models."""
    if restore_models is None:
        return run_backtest(reader, config, output)
    return evaluate_model_versions(reader, config, output, restore_models=restore_models)


def _run(pipeline: PipelineName, reader: InputReader, config: RunConfig, output: Path,
         *, restore_models: Path | None) -> Report:
    catalog = forecast_catalog({"backtest_output": str(output.resolve()),
                                "restore_models": str(restore_models.resolve()) if restore_models else None})
    catalog["verified_price_snapshot"] = MemoryDataset(data=reader.price_snapshot, copy_mode="assign")
    catalog["forecast_run_config"] = MemoryDataset(data=config, copy_mode="assign")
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
    manifest, tables = read_local(args.snapshot)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Evaluation requires its configured input snapshot")
    run_backtest(InputReader(tables), config, args.output)
