"""Bind a newly collected snapshot to the standard backtest."""
from kedro.pipeline import Node, Pipeline

from forecasts.backtest.pipeline import create_pipeline as backtest_pipeline
from forecasts.config import RunConfig
from forecasts.datasets import RunConfigDataset
from forecasts.run_directory import bind_run_config
from forecasts.inputs.declared_snapshot import CollectedSnapshot, load_verified_snapshot_prices, publish_price_snapshot
from forecasts.inputs.input_types import Report
from forecasts.model.operations import table_node


PREPARE_BACKTEST_SNAPSHOT_NAMESPACE = "prepare_backtest_snapshot"


class BoundRunConfigDataset(RunConfigDataset):
    """Publish the settings bound to the collected snapshot before fitting begins."""

    def save(self, data: RunConfig) -> None:
        bind_run_config(self.filepath.parent, data)

    def _exists(self) -> bool:
        return self.filepath.is_file()


def bind_snapshot_to_run_config(run_settings: Report, snapshot: CollectedSnapshot) -> RunConfig:
    """Validate the experiment settings with the identity emitted by collection."""
    return RunConfig.from_dict({**run_settings, "snapshot_id": str(snapshot.snapshot_id)})


def prepare_backtest_snapshot() -> Pipeline:
    """Publish snapshot prices and bind their identity to the effective configuration."""
    return Pipeline([
        Node(publish_price_snapshot, ["snapshot_declaration", "params:snapshot_destination"], "collected_snapshot"),
        Node(bind_snapshot_to_run_config, ["backtest_settings", "collected_snapshot"], "snapshot_run_config"),
        table_node(load_verified_snapshot_prices, "collected_snapshot", "verified_snapshot_prices"),
    ], namespace=PREPARE_BACKTEST_SNAPSHOT_NAMESPACE, inputs={"snapshot_declaration", "backtest_settings"},
       parameters="snapshot_destination", outputs={"verified_snapshot_prices", "snapshot_run_config"})


def create_pipeline() -> Pipeline:
    """Feed the collected snapshot and bound settings to the standard backtest."""
    return prepare_backtest_snapshot() + Pipeline(
        backtest_pipeline(),
        inputs={"verified_price_snapshot": "verified_snapshot_prices", "forecast_run_config": "snapshot_run_config"},
        outputs={"backtest.day_ahead_features": "source_backtest.day_ahead_features"},
    )
