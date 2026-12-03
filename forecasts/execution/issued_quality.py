"""Measure an issued forecast against a pinned snapshot of realised prices."""

import argparse
from datetime import date, datetime
from pathlib import Path
from typing import cast

import mlflow

from forecasts.evaluation.scoring import metrics
from forecasts.inputs.prices import latest_versions, read_prices
from forecasts.inputs.snapshot import read_local
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import read
from forecasts.operations.settings import Settings


def record_quality(settings: Settings, day: date, snapshot: Path) -> str:
    """Track model and reference quality against an explicitly chosen truth snapshot."""
    if settings.mlflow_app is None:
        raise ValueError("Quality tracking requires a registry-enabled release")
    edition = read(settings, day)
    registration = edition["fit_receipt"]["registration"]
    manifest, tables = read_local(snapshot)
    actuals = latest_versions(read_prices(tables["prices"]))
    outcomes = dict(zip(actuals["valid_utc"], actuals["price_eur_mwh"], strict=True))
    quarters = edition["quarters"]
    truth = [outcomes.get(datetime.fromisoformat(row["delivery_utc"])) for row in quarters]
    missing = [row["delivery_utc"] for row, value in zip(quarters, truth, strict=True) if value is None]
    if missing:
        raise ValueError(f"{day}: truth snapshot {manifest['snapshot_id']} lacks {len(missing)} outcomes, first {missing[0]}")
    values = cast(list[float], truth)
    mlflow.set_tracking_uri(settings.mlflow_app)
    client = mlflow.MlflowClient()
    experiment = client.get_experiment_by_name("forecast-issued-quality")
    experiment_id = experiment.experiment_id if experiment else client.create_experiment("forecast-issued-quality")
    run = client.create_run(experiment_id, tags={
        "delivery_date": str(day),
        "forecast_model_version_id": edition["model_version_id"],
        "registered_model": registration["name"],
        "registry_version": str(registration["version"]),
        "truth_snapshot_id": manifest["snapshot_id"],
        "forecast_mode": edition["mode"],
    })
    run_id = run.info.run_id
    try:
        for method in ("prices", "reference"):
            for name, result in metrics(values, [row[method] for row in quarters], [day] * len(quarters)).items():
                client.log_metric(run_id, f"{method}.{name}", result)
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
