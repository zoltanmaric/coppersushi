"""Copy selected local evaluation records to the managed MLflow App."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from mlflow.entities import Metric

from forecasts.execution.tracking import local_tracking_client, tracking_client
from forecasts.execution.workflow_evidence import retain_workflow
from forecasts.provenance import digest

if TYPE_CHECKING:
    from mlflow import MlflowClient
    from mlflow.entities import Run


EXPERIMENT = "germany-luxembourg"


def restore_execution(client: "MlflowClient", forecast_run: str, destination: Path) -> None:
    """Restore the only complete execution with the requested forecast run ID."""
    experiment = client.get_experiment_by_name(EXPERIMENT)
    if experiment is None:
        raise ValueError(f"No shared forecast experiment for {forecast_run}")
    query = f"tags.forecast_run = '{forecast_run}' AND tags.record_type = 'execution' AND attributes.status = 'FINISHED'"
    runs = client.search_runs([experiment.experiment_id], filter_string=query)
    if len(runs) != 1:
        raise ValueError(f"Expected one retained execution for {forecast_run}, found {len(runs)}")
    if destination.exists():
        raise FileExistsError(f"Recover or relocate the incomplete local run {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temporary:
        artifacts = Path(client.download_artifacts(runs[0].info.run_id, "run", temporary))
        artifacts.rename(destination)


def migrate(source: "MlflowClient", target: "MlflowClient", run_id: str) -> str:
    """Retain the selected execution and its comparison children."""
    parent = source.get_run(run_id)
    if parent.data.tags.get("record_type") != "execution":
        raise ValueError(f"{run_id} does not identify a forecast execution")
    if parent.info.status not in {"FINISHED", "FAILED", "KILLED"}:
        raise ValueError(f"Cannot migrate an active execution {run_id}")
    experiment = target.get_experiment_by_name(EXPERIMENT)
    experiment_id = experiment.experiment_id if experiment else target.create_experiment(EXPERIMENT)
    copied = _copy_run(source, target, experiment_id, parent, None)
    for child in source.search_runs([parent.info.experiment_id], filter_string=f"tags.mlflow.parentRunId = '{run_id}'"):
        _copy_run(source, target, experiment_id, child, copied)
    return copied


def _copy_run(source: "MlflowClient", target: "MlflowClient", experiment: str,
              run: "Run", parent: str | None) -> str:
    original = run.info.run_id
    previous = target.search_runs([experiment], filter_string=f"tags.original_mlflow_run_id = '{original}'")
    if len(previous) > 1:
        raise ValueError(f"Multiple imports already exist for {original}")
    tags = dict(run.data.tags, original_mlflow_run_id=original)
    if parent is not None:
        tags["mlflow.parentRunId"] = parent
    if previous:
        imported = previous[0].info.run_id
        if previous[0].data.tags.get("migration_verified") == "true":
            return imported
    else:
        imported = target.create_run(experiment, start_time=run.info.start_time, tags=tags).info.run_id
    original_note = tags.get("mlflow.note.content", "")
    if original in original_note:
        target.set_tag(imported, "mlflow.note.content", original_note.replace(original, imported))
    for key, value in run.data.params.items():
        target.log_param(imported, key, value)
    for key in run.data.metrics:
        actual = {(item.timestamp, item.step, item.value)
                  for item in target.get_metric_history(imported, key)}
        history = source.get_metric_history(original, key)
        for offset in range(0, len(history), 1000):
            missing: list[Metric] = [item for item in history[offset:offset + 1000] if (item.timestamp, item.step, item.value) not in actual]
            if missing:
                target.log_batch(imported, metrics=missing)
    with TemporaryDirectory() as temporary:
        local = Path(temporary) / "source"
        local.mkdir()
        remote = Path(temporary) / "target"
        remote.mkdir()
        for item in source.list_artifacts(original):
            source.download_artifacts(original, item.path, str(local))
        for path in sorted(local.iterdir()):
            if path.is_dir():
                target.log_artifacts(imported, str(path), path.name)
            else:
                target.log_artifact(imported, str(path))
        for item in source.list_artifacts(original):
            target.download_artifacts(imported, item.path, str(remote))
        expected = {p.relative_to(local): digest(p) for p in local.rglob("*") if p.is_file()}
        actual_files = {p.relative_to(remote): digest(p) for p in remote.rglob("*") if p.is_file()}
        if expected != actual_files:
            raise ValueError(f"Artifact verification failed for {original}")
    pathspec = run.data.tags.get("metaflow_run")
    if parent is None and pathspec:
        try:
            retain_workflow(target, imported, pathspec)
        except FileNotFoundError as error:
            missing_file = Path(error.filename).name if error.filename else pathspec
            target.set_tag(imported, "metaflow_evidence", f"Missing {missing_file} for {pathspec}")
            target.set_terminated(imported, status="FAILED")
            raise
    elif parent is None:
        target.set_tag(imported, "metaflow_evidence", "no Metaflow run recorded in source")
    target.set_terminated(imported, status=run.info.status, end_time=run.info.end_time)
    target.set_tag(imported, "migration_verified", "true")
    return imported


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", nargs="+", help="Original MLflow execution IDs selected for retention")
    args = parser.parse_args()
    source = local_tracking_client()
    target = tracking_client()
    if source.tracking_uri == target.tracking_uri:
        parser.error("Set FORECAST_MLFLOW_APP to the destination App")
    failures = []
    for run_id in args.run_id:
        try:
            print(f"{run_id} -> {migrate(source, target, run_id)}", flush=True)
        except FileNotFoundError as error:
            failures.append(run_id)
            print(f"{run_id}: {error}", flush=True)
    if failures:
        raise SystemExit(f"Missing evidence for {len(failures)} selected executions")


if __name__ == "__main__":
    main()
