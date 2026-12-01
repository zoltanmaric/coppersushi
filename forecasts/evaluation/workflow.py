"""Run the local backtest as explicit feature, forecast and scoring stages."""
import argparse
import json
from pathlib import Path
from typing import cast

from kedro.io import AbstractDataset, DataCatalog, MemoryDataset
from kedro.pipeline import Pipeline
from kedro.runner import SequentialRunner
from kedro_datasets.json import JSONDataset
from kedro_datasets.polars import EagerPolarsDataset
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import BacktestArtifacts
from forecasts.evaluation.fit_pipeline import training_partitions_catalog, training_pipeline
from forecasts.evaluation.forecast_pipeline import forecast_pipeline
from forecasts.evaluation.score_pipeline import scoring_pipeline
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local
from forecasts.model.features import RequestedQuarters, historical_feature_requests, period_feature_operation, requested_quarters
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


BACKTEST_RESULT_FILES = {
    "prepare_day_ahead_features.delivery_quarters": "delivery_quarters.parquet",
    "prepare_day_ahead_features.as_of_price_features": "as_of_price_features.parquet",
    "prepare_day_ahead_features.calendar_features": "calendar_features.parquet",
    "day_ahead_price_features": "features.parquet",
    "published_fit_records": "fit_diagnostics.json",
    "forecast_delivery_days.forecast_quarters": "forecast_quarters.parquet",
    "day_ahead_forecasts": "evaluation_predictions.parquet",
    "evaluate_forecasts.raw_crossings": "raw_crossings.json",
    "evaluate_forecasts.scored_predictions": "predictions.parquet",
    "evaluation_report": "report.json",
}


def backtest_results_catalog(output: Path) -> dict[str, AbstractDataset]:
    """Bind the conventional saved evaluation outputs to the runner."""
    datasets: dict[str, AbstractDataset] = {}
    for name, filename in BACKTEST_RESULT_FILES.items():
        path = str(output / filename)
        if filename.endswith(".parquet"):
            datasets[name] = EagerPolarsDataset(filepath=path, file_format="parquet", save_args={"compression": "zstd"})
        else:
            datasets[name] = JSONDataset(filepath=path, save_args={"indent": 2, "allow_nan": False})
    return {**datasets, **training_partitions_catalog(output)}


def evaluate(reader: InputReader, config: RunConfig, output: Path, restore_models: Path | None = None) -> Report:
    """Run the registered evaluation on a verified snapshot and persist its scored outputs."""
    graph = backtest_pipeline()
    catalog = DataCatalog({
        **{name: MemoryDataset(copy_mode="assign") for name in graph.datasets()},
        **backtest_results_catalog(output),
        "verified_price_snapshot": MemoryDataset(data=reader.price_snapshot, copy_mode="assign"),
        "forecast_run_config": MemoryDataset(data=config, copy_mode="assign"),
        "params:fit_storage": MemoryDataset(data=BacktestArtifacts(output, restore_models), copy_mode="assign"),
    })
    SequentialRunner().run(graph, catalog)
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
    args.output.mkdir(parents=True, exist_ok=False)
    evaluate(InputReader(tables), config, args.output)


if __name__ == "__main__":
    main()
