"""Run the local backtest as explicit feature, forecast and scoring stages."""
import argparse
import json
from pathlib import Path
from typing import cast

from kedro.io import MemoryDataset
from kedro.pipeline import Pipeline
from kedro.runner import SequentialRunner
from pandera.typing.polars import DataFrame

from forecasts.catalog import forecast_catalog
from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import bind_run_config
from forecasts.evaluation.fit_pipeline import training_pipeline
from forecasts.evaluation.forecast_pipeline import forecast_pipeline
from forecasts.evaluation.score_pipeline import scoring_pipeline
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local
from forecasts.model.price_features import RequestedQuarters
from forecasts.model.features import historical_feature_requests, period_feature_operation, requested_quarters
from forecasts.model.operations import table_node


def schedule_delivery_quarters(config: RunConfig) -> DataFrame[RequestedQuarters]:
    """Identify every physical quarter and its forecast information cutoff."""
    requests = historical_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
    return requested_quarters(requests)


def backtest_pipeline() -> Pipeline:
    """The executable evaluation shared by the tracked runner, local CLI and Viz."""
    prices, config = "verified_price_snapshot", "forecast_run_config"
    features = "day_ahead_price_features"
    return Pipeline([
        Pipeline([table_node(schedule_delivery_quarters, config, "delivery_quarters"), period_feature_operation()],
                 namespace="prepare_day_ahead_features", inputs={"prices": prices, config: config}, outputs=features),
        training_pipeline(),
        forecast_pipeline(),
        scoring_pipeline(),
    ])


def evaluate(reader: InputReader, config: RunConfig, output: Path, restore_models: Path | None = None) -> Report:
    """Run the registered evaluation on a verified snapshot and persist its scored outputs."""
    bind_run_config(output, config)
    catalog = forecast_catalog({"backtest_output": str(output.resolve()),
                                "restore_models": str(restore_models.resolve()) if restore_models else None})
    catalog["verified_price_snapshot"] = MemoryDataset(data=reader.price_snapshot, copy_mode="assign")
    catalog["forecast_run_config"] = MemoryDataset(data=config, copy_mode="assign")
    SequentialRunner().run(backtest_pipeline(), catalog)
    return cast(Report, catalog.load("evaluation_report"))


def main() -> None:
    """Evaluate a fixed local snapshot into a new output directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "run-config.json")
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = RunConfig.from_dict(json.loads(args.config.read_text()))
    manifest, tables = read_local(args.snapshot)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Evaluation requires its configured input snapshot")
    evaluate(InputReader(tables), config, args.output)


if __name__ == "__main__":
    main()
