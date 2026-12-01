"""Run the local backtest as explicit feature, forecast and scoring stages."""
import argparse
import json
from pathlib import Path
from typing import TypedDict, cast

from kedro.io import AbstractDataset, DataCatalog, MemoryDataset
from kedro.pipeline import Node, Pipeline
from kedro.runner import SequentialRunner
from kedro_datasets.json import JSONDataset
from kedro_datasets.polars import EagerPolarsDataset
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import BacktestArtifacts, FitRecord
from forecasts.evaluation.fit_pipeline import training_partitions_catalog, training_pipeline
from forecasts.evaluation.forecast_pipeline import forecast_pipeline
from forecasts.evaluation.contracts import BacktestPredictions, Predictions, ScoredPredictions
from forecasts.evaluation.scoring import score_forecasts
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions
from forecasts.inputs.selection import InputReader, realized_prices
from forecasts.inputs.snapshot import read_local
from forecasts.model.features import build_day_ahead_price_features, historical_feature_requests
from forecasts.model.operations import table_node
from forecasts.model.tables import Features


class ScoredEvaluation(TypedDict):
    scored_predictions: DataFrame[ScoredPredictions]
    evaluation_report: Report


def prepare_features(prices: DataFrame[PriceVersions], config: RunConfig) -> DataFrame[Features]:
    """Build the training history and scored delivery days at their original cutoffs."""
    requests = historical_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
    return build_day_ahead_price_features(prices, requests)


def score_predictions(rows: DataFrame[Predictions], fits: list[FitRecord], crossings: dict[str, int],
                      prices: DataFrame[PriceVersions], config: RunConfig) -> ScoredEvaluation:
    """Join realised outcomes only after the period's predictions are fixed."""
    folds = [{k: v for k, v in fit.items() if k != "files_sha256"} for fit in fits]
    predictions = BacktestPredictions(rows, folds, [], crossings)
    result = score_forecasts(predictions, realized_prices(prices), config)
    return ScoredEvaluation(scored_predictions=result.rows, evaluation_report=result.report)


def backtest_pipeline() -> Pipeline:
    """The executable evaluation shared by the tracked runner, local CLI and Viz."""
    prices, config = "verified_price_snapshot", "forecast_run_config"
    features, fits, predictions = "day_ahead_price_features", "fit_diagnostics", "evaluation_predictions"
    return Pipeline([
        table_node(prepare_features, [prices, config], features),
        training_pipeline(),
        forecast_pipeline(),
        Node(score_predictions, [predictions, fits, "raw_crossings", prices, config],
             {"scored_predictions": "scored_predictions", "evaluation_report": "evaluation_report"}),
    ])


BACKTEST_RESULT_FILES = {
    "day_ahead_price_features": "features.parquet",
    "fit_diagnostics": "fit_diagnostics.json",
    "forecast_delivery_days.forecast_quarters": "forecast_quarters.parquet",
    "evaluation_predictions": "evaluation_predictions.parquet",
    "raw_crossings": "raw_crossings.json",
    "scored_predictions": "predictions.parquet",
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
        "backtest_artifacts": MemoryDataset(data=BacktestArtifacts(output, restore_models), copy_mode="assign"),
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
