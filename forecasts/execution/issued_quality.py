"""Measure an issued forecast against a pinned snapshot of realised prices."""

import argparse
import json
from datetime import date
from pathlib import Path
from typing import cast

import mlflow
from kedro.io import DataCatalog, MemoryDataset
from kedro.runner import SequentialRunner
from pydantic import TypeAdapter

from forecasts.daily import QuarterForecast
from forecasts.inputs.input_types import SnapshotId
from forecasts.inputs.prices import read_prices
from forecasts.inputs.snapshot import read_local
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import read
from forecasts.operations.registry import Registration
from forecasts.operations.settings import Settings
from forecasts.pipeline_names import PipelineName
from forecasts.pipeline_registry import register_pipelines


def record_quality(settings: Settings, day: date, snapshot: Path) -> str:
    """Track model and reference quality against an explicitly chosen truth snapshot."""
    if settings.replay is not None:
        raise ValueError("Issued quality requires a witnessed live edition")
    if settings.mlflow_app is None:
        raise ValueError("Quality tracking requires a registry-enabled release")
    edition = read(settings, day)
    registration = Registration.model_validate(edition["fit_receipt"]["registration"])
    manifest, tables = read_local(snapshot)
    snapshot_id = SnapshotId(manifest["snapshot_id"])
    quarters = TypeAdapter(list[QuarterForecast]).validate_json(json.dumps(edition["quarters"]))
    catalog = DataCatalog({
        "issued_forecast_quarters": MemoryDataset(data=quarters, copy_mode="assign"),
        "issued_delivery_date": MemoryDataset(data=day),
        "truth_snapshot_id": MemoryDataset(data=snapshot_id),
        "truth_price_revisions": MemoryDataset(data=read_prices(tables["prices"]), copy_mode="assign"),
    })
    outputs = SequentialRunner().run(register_pipelines()[PipelineName.SCORE_ISSUED_FORECAST], catalog)
    scores = cast(dict[str, float | int], outputs["issued_forecast_scores"].load())
    mlflow.set_tracking_uri(settings.mlflow_app)
    client = mlflow.MlflowClient()
    experiment = client.get_experiment_by_name("forecast-issued-quality")
    experiment_id = experiment.experiment_id if experiment else client.create_experiment("forecast-issued-quality")
    run = client.create_run(experiment_id, tags={
        "delivery_date": str(day),
        "forecast_model_version_id": edition["model_version_id"],
        "registered_model": registration.name,
        "registry_version": str(registration.version),
        "truth_snapshot_id": snapshot_id,
        "forecast_mode": edition["mode"],
    })
    run_id = run.info.run_id
    try:
        for name, result in scores.items():
            client.log_metric(run_id, name, result)
        client.log_dict(run_id, edition["fit_receipt"], "fit-receipt.json")
        client.log_dict(run_id, manifest, "truth-manifest.json")
    except BaseException:
        client.set_terminated(run_id, status="FAILED")
        raise
    client.set_terminated(run_id)
    return run_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--delivery-date", type=date.fromisoformat, required=True)
    parser.add_argument("--truth-snapshot", type=Path, required=True)
    args = parser.parse_args()
    settings = settings_from_pin(args.config_pin.read_text())
    print(record_quality(settings, args.delivery_date, args.truth_snapshot))
