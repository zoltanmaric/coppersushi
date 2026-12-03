"""Copy selected local evaluation records to the managed MLflow App."""

import argparse
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Literal, TYPE_CHECKING

from mlflow.entities import Metric
from pydantic import BaseModel, TypeAdapter

from forecasts.execution import data_root
from forecasts.execution.tracking import local_tracking_client, tracking_client
from forecasts.execution.workflow_evidence import retain_workflow
from forecasts.operations.artifacts import RunId, Sha256, under
from forecasts.provenance import digest

if TYPE_CHECKING:
    from mlflow import MlflowClient
    from mlflow.entities import Run


EXPERIMENT = "germany-luxembourg"
REPRODUCTION_FILES = frozenset({"code.tar", "config.json", "features.parquet", "predictions.parquet", "report.json"})
PIXI_FILES = frozenset({"pixi.lock", "pyproject.toml"})


class RecordedRuntime(BaseModel):
    """The interpreter, platform and installed versions captured by an execution."""

    system: str
    machine: str
    python: str
    packages: dict[str, str]


class CompletedArtifacts(BaseModel):
    """The completed execution's identity and checksums for its retained files."""

    run_id: str
    exploratory: bool
    code_sha256: Sha256 | None = None
    environment: RecordedRuntime
    environment_manager: Literal["pixi"] | None = None
    lock_sha256: Sha256
    project_sha256: Sha256 | None = None
    artifacts: dict[str, Sha256]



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
        artifacts = _download_completed_artifacts(client, runs[0].info.run_id, temporary, forecast_run)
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
    completed = parent is None and run.info.status == "FINISHED"
    pathspec = run.data.tags.get("metaflow_run") if parent is None else None
    forecast_run = tags.get("forecast_run")
    failed_source = _failed_run_directory(forecast_run) if parent is None and not completed else None
    exported = False
    if previous:
        imported = previous[0].info.run_id
        if previous[0].data.tags.get("migration_verified") == "true":
            retained_tags = previous[0].data.tags
            exported = (not pathspec or retained_tags.get("metaflow_config_export") == "not assigned"
                        or bool(retained_tags.get("metaflow_config_sha256")))
            if completed:
                try:
                    with TemporaryDirectory() as temporary:
                        _download_completed_artifacts(target, imported, temporary, forecast_run)
                except (FileNotFoundError, ValueError):
                    target.set_tag(imported, "migration_verified", "false")
                else:
                    if exported:
                        return imported
            elif exported and failed_source is None:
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
    try:
        config = _copy_artifacts(source, target, original, imported, completed, forecast_run,
                                 failed_source=failed_source, allow_retained_files=parent is None and not completed)
    except (FileNotFoundError, ValueError) as error:
        target.set_tag(imported, "migration_evidence", str(error))
        target.set_tag(imported, "migration_verified", "false")
        target.set_terminated(imported, status="FAILED")
        raise
    if completed:
        target.set_tag(imported, "migration_evidence", "completed artifact manifest verified")
    if pathspec and not exported:
        try:
            retain_workflow(target, imported, pathspec, config=config)
        except (FileNotFoundError, ValueError) as error:
            missing_file = Path(error.filename).name if isinstance(error, FileNotFoundError) and error.filename else str(error)
            target.set_tag(imported, "metaflow_evidence", missing_file)
            target.set_tag(imported, "migration_verified", "false")
            target.set_terminated(imported, status="FAILED")
            raise
    elif parent is None and not pathspec:
        target.set_tag(imported, "metaflow_evidence", "no Metaflow run recorded in source")
    target.set_terminated(imported, status=run.info.status, end_time=run.info.end_time)
    target.set_tag(imported, "migration_verified", "true")
    return imported


def _copy_artifacts(source: "MlflowClient", target: "MlflowClient", original: str, imported: str,
                    completed: bool, forecast_run: str | None, *, failed_source: Path | None,
                    allow_retained_files: bool) -> bytes | None:
    with TemporaryDirectory() as temporary:
        local = Path(temporary) / "source"
        local.mkdir()
        remote = Path(temporary) / "target"
        remote.mkdir()
        items = source.list_artifacts(original)
        for item in items:
            source.download_artifacts(original, item.path, str(local))
        if completed:
            _verify_completed_artifacts(local / "run", forecast_run)
        if failed_source is not None:
            _recover_failed_files(failed_source, local / "run")
        copied = sorted(local.iterdir())
        for path in copied:
            if path.is_dir():
                target.log_artifacts(imported, str(path), path.name)
            else:
                target.log_artifact(imported, str(path))
        for path in copied:
            target.download_artifacts(imported, path.name, str(remote))
        if completed:
            _verify_completed_artifacts(remote / "run", forecast_run)
        expected = {p.relative_to(local): digest(p) for p in local.rglob("*") if p.is_file()}
        actual_files = {p.relative_to(remote): digest(p) for p in remote.rglob("*") if p.is_file()}
        names = expected.keys() if allow_retained_files else expected.keys() | actual_files.keys()
        mismatches = sorted(path.as_posix() for path in names if expected.get(path) != actual_files.get(path))
        if mismatches:
            raise ValueError(f"Run {original} has mismatched copied artifacts: {', '.join(mismatches)}")
        config = local / "run" / "config.json"
        return config.read_bytes() if config.is_file() else None


def _failed_run_directory(forecast_run: str | None) -> Path | None:
    if forecast_run is None:
        return None
    run_id = TypeAdapter(RunId).validate_python(forecast_run)
    source = data_root() / "runs" / run_id
    return source if (source / "manifest.json").is_file() else None


def _recover_failed_files(source: Path, destination: Path) -> None:
    """Merge a legacy failure's named local output with its tracked artifacts."""
    manifest = source / "manifest.json"
    if json.loads(manifest.read_bytes()).get("run_id") != source.name:
        raise ValueError(f"Local recovery manifest disagrees with forecast run {source.name}")
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        target = destination / path.relative_to(source)
        if target.is_file() and digest(target) != digest(path):
            raise ValueError(f"Local recovery disagrees with retained artifact run/{path.relative_to(source)}")
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(path, target)


def _download_completed_artifacts(client: "MlflowClient", run_id: str, destination: str,
                                  forecast_run: str | None) -> Path:
    if not client.list_artifacts(run_id, "run"):
        raise FileNotFoundError(f"Run {forecast_run} lacks declared artifact run/manifest.json")
    artifacts = Path(client.download_artifacts(run_id, "run", destination))
    _verify_completed_artifacts(artifacts, forecast_run)
    return artifacts


def _verify_completed_artifacts(directory: Path, forecast_run: str | None) -> None:
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("Missing run/manifest.json")
    manifest = CompletedArtifacts.model_validate_json(manifest_path.read_bytes())
    if forecast_run is None or manifest.run_id != forecast_run:
        raise ValueError("Completed run artifact manifest disagrees with the tracked forecast run ID")
    pixi = manifest.environment_manager == "pixi"
    runtime_files = PIXI_FILES if pixi else {"requirements-lock.txt"}
    missing = (REPRODUCTION_FILES | runtime_files) - manifest.artifacts.keys()
    if missing:
        raise ValueError(f"Run {forecast_run} manifest omits required artifacts: {', '.join(sorted(missing))}")
    locks: dict[str, str | None] = {"pixi.lock" if pixi else "requirements-lock.txt": manifest.lock_sha256}
    if pixi or manifest.code_sha256 is not None:
        locks["code.tar"] = manifest.code_sha256
    if pixi:
        locks["pyproject.toml"] = manifest.project_sha256
    for name, expected in locks.items():
        if manifest.artifacts[name] != expected:
            raise ValueError(f"Run {forecast_run} manifest checksum disagrees for run/{name}")
    models: dict[Path, set[str]] = {}
    for name, expected in manifest.artifacts.items():
        path = under(directory, name)
        if not path.is_file():
            raise FileNotFoundError(f"Run {forecast_run} lacks declared artifact run/{name}")
        if digest(path) != expected:
            raise ValueError(f"Run {forecast_run} checksum mismatch for run/{name}")
        relative = path.relative_to(directory)
        if len(relative.parts) == 3 and relative.parts[0] == "models":
            models.setdefault(relative.parent, set()).add(relative.name)
    if not models:
        raise ValueError(f"Run {forecast_run} manifest has no saved model versions under run/models")
    for folder, files in models.items():
        if "reference.json" not in files or not any(name.endswith(".cbm") for name in files):
            raise ValueError(f"Run {forecast_run} has incomplete saved model files in run/{folder.as_posix()}")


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
        except (FileNotFoundError, ValueError) as error:
            failures.append(run_id)
            print(f"{run_id}: {error}", flush=True)
    if failures:
        raise SystemExit(f"Invalid or missing evidence for {len(failures)} selected executions")


if __name__ == "__main__":
    main()
