"""Run the registered backtest and retain its evaluation outputs."""
import argparse
import json
from pathlib import Path
from typing import cast

from kedro.io import MemoryDataset
from kedro.runner import SequentialRunner

from forecasts.catalog import PROJECT, forecast_catalog
from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import bind_run_config
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local


def evaluate(reader: InputReader, config: RunConfig, output: Path, restore_models: Path | None = None) -> Report:
    """Run the registered evaluation on a verified snapshot and persist its scored outputs."""
    from forecasts.pipelines.backtest.pipeline import create_pipeline as backtest
    from forecasts.pipelines.evaluate_model_versions.pipeline import create_pipeline as evaluate_model_versions

    bind_run_config(output, config)
    catalog = forecast_catalog({"backtest_output": str(output.resolve()),
                                "restore_models": str(restore_models.resolve()) if restore_models else None})
    catalog["verified_price_snapshot"] = MemoryDataset(data=reader.price_snapshot, copy_mode="assign")
    catalog["forecast_run_config"] = MemoryDataset(data=config, copy_mode="assign")
    catalog["params:backtest_output"] = MemoryDataset(data=output.resolve())
    pipeline = evaluate_model_versions() if restore_models else backtest()
    SequentialRunner().run(pipeline, catalog)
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
    evaluate(InputReader(tables), config, args.output)
