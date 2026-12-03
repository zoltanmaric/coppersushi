"""Store forecast execution provenance and review records in MLflow."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING

from forecasts.config import RunConfig
from forecasts.execution import data_root
from forecasts.inputs.input_types import Report
from forecasts.inputs.snapshot import canonical
from forecasts.model.coverage import STATIC_INPUT_POLICY
from forecasts.provenance import digest

if TYPE_CHECKING:
    from mlflow import MlflowClient
    from mlflow.entities import Run


APPROACHES = {
    "prices": ("Baseline · CatBoost prices + calendar", "Uses earlier prices and calendar information."),
    "reference": ("Benchmark · historical prices + past-error intervals", "Averages yesterday and last week's same-clock prices, with missing-history fallbacks and training-only error intervals."),
}


@contextmanager
def record_execution(directory: Path, config: RunConfig) -> Iterator[str]:
    """Record a running execution and its outcome around the Metaflow subprocess."""
    client = tracking_client()
    run_id = _start_tracking(client, directory, config)
    try:
        yield run_id
    except BaseException as error:
        try:
            _record_failure(client, run_id, directory, error)
        except Exception as tracking_error:
            error.add_note(f"Could not record the failed MLflow outcome: {tracking_error}")
        raise
    else:
        client.set_terminated(run_id)


def _record_failure(client: MlflowClient, run_id: str, directory: Path, error: BaseException) -> None:
    interrupted = isinstance(error, (KeyboardInterrupt, SystemExit)) or (
        isinstance(error, subprocess.CalledProcessError) and error.returncode in (-2, -15, 130, 143))
    status = "KILLED" if interrupted else "FAILED"
    try:
        client.set_tag(run_id, "failure_type", type(error).__name__)
        if isinstance(error, subprocess.CalledProcessError):
            client.set_tag(run_id, "failure_exit_code", str(error.returncode))
        if os.environ.get("FORECAST_MLFLOW_APP") is not None:
            try:
                client.log_artifacts(run_id, str(directory), artifact_path="run")
            except Exception as upload_error:
                error.add_note(f"Could not retain failed forecast artifacts: {upload_error}")
                client.set_tag(run_id, "run_evidence", f"unavailable: {type(upload_error).__name__}")
            else:
                client.set_tag(run_id, "run_evidence", "retained")
    finally:
        client.set_terminated(run_id, status=status)


def record_comparisons(directory: Path, config: RunConfig, report: Report, metaflow_run: str, mlflow_run: str) -> None:
    """Record comparison children and artifacts under the active execution."""
    client = tracking_client()
    parent = client.get_run(mlflow_run)
    client.set_tag(mlflow_run, "metaflow_run", metaflow_run)
    for feature_set, scores in report["metrics"].items():
        name, description = APPROACHES[feature_set]
        child = client.create_run(parent.info.experiment_id, tags={
            "mlflow.parentRunId": mlflow_run, "mlflow.runName": name,
            "mlflow.note.content": description + " Aggregate comparison across monthly fits; Duration measures result logging, not separately timed training.",
            "record_type": "comparison", "timing_semantics": "logging_only",
            "feature_set": feature_set, "snapshot_id": config.snapshot_id,
            "code_revision": parent.data.tags["code_revision"], "metaflow_run": metaflow_run,
        })
        child_id = child.info.run_id
        try:
            for key in ("evaluation_start", "end_exclusive"):
                client.log_param(child_id, key, getattr(config, key).isoformat())
            for key, value in scores.items():
                if isinstance(value, (float, int)):
                    client.log_metric(child_id, key, value)
            client.log_text(child_id, json.dumps(config.features.get(feature_set, []), indent=2), "features.json")
        except BaseException:
            client.set_terminated(child_id, status="FAILED")
            raise
        else:
            client.set_terminated(child_id)
    client.log_artifacts(mlflow_run, str(directory), artifact_path="run")


def finish(directory: Path, mlflow_run: str, metaflow_run: str) -> Report:
    """Hash saved artifacts and record the completed provenance manifest."""
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.update(mlflow_run_id=mlflow_run, metaflow_run_id=metaflow_run, input_policy=STATIC_INPUT_POLICY,
                    artifacts={str(p.relative_to(directory)): digest(p) for p in sorted(directory.rglob('*')) if p.is_file() and p != path})
    path.write_bytes(canonical(manifest))
    # The final provenance record also belongs in tracking, after identifiers are known.
    tracking_client().log_artifact(mlflow_run, str(path), artifact_path="run")
    return manifest


def tracking_client() -> MlflowClient:
    """Open the configured app, or a disposable local tracking store."""
    import mlflow
    from pydantic import TypeAdapter

    from forecasts.operations.settings import MLflowApp

    app = os.environ.get("FORECAST_MLFLOW_APP")
    if app is not None:
        uri = TypeAdapter(MLflowApp).validate_python(app)
        mlflow.set_tracking_uri(uri)
        return mlflow.MlflowClient(tracking_uri=uri)
    return local_tracking_client()


def local_tracking_client() -> MlflowClient:
    """Open the local SQLite store for exploratory work or migration."""
    from mlflow import MlflowClient

    tracking = data_root() / "tracking"
    tracking.mkdir(parents=True, exist_ok=True)
    return MlflowClient(tracking_uri=f"sqlite:///{tracking / 'mlflow.db'}")


def retained_run(client: MlflowClient, run_id: str) -> Run:
    """Find a run by current ID or its retained legacy identifier."""
    from mlflow.exceptions import MlflowException

    try:
        return client.get_run(run_id)
    except MlflowException as error:
        if error.error_code != "RESOURCE_DOES_NOT_EXIST" or not os.environ.get("FORECAST_MLFLOW_APP"):
            raise
        experiment = client.get_experiment_by_name("germany-luxembourg")
        if experiment is None or len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
            raise
        matches = client.search_runs([experiment.experiment_id], filter_string=(
            f"tags.original_mlflow_run_id = '{run_id}' AND tags.migration_verified = 'true'"
        ))
        if len(matches) != 1:
            raise
        return matches[0]


def _start_tracking(client: MlflowClient, directory: Path, config: RunConfig) -> str:
    shared = os.environ.get("FORECAST_MLFLOW_APP") is not None
    name = "germany-luxembourg" if shared else "germany-luxembourg-local"
    experiment = client.get_experiment_by_name(name)
    experiment_id = experiment.experiment_id if experiment else client.create_experiment(
        name, artifact_location=None if shared else (data_root() / "tracking/artifacts").as_uri())
    manifest = json.loads((directory / "manifest.json").read_text())
    label = "Exploratory prices/calendar baseline" if manifest["exploratory"] else "Prices/calendar baseline"
    run = client.create_run(experiment_id, tags={
        "mlflow.runName": f"{label} · {config.evaluation_start} to {config.end_exclusive} (exclusive)",
        "mlflow.note.content": "Monthly expanding evaluation. Acceptance is a separate review decision. Duration spans orchestration, input loading, evaluation and result recording.",
        "record_type": "execution", "execution_role": "evaluation",
        "timing_semantics": "orchestration_and_computation",
        "snapshot_id": config.snapshot_id, "code_revision": manifest["code_revision"],
        "model_method": config.model_method,
        "forecast_run": manifest["run_id"], "exploratory": str(manifest["exploratory"]),
        "experiment_fingerprint": manifest["experiment_fingerprint"],
    })
    try:
        for key in ("train_start", "evaluation_start", "end_exclusive"):
            client.log_param(run.info.run_id, key, getattr(config, key).isoformat())
        for key, value in asdict(config.catboost).items():
            client.log_param(run.info.run_id, key, value)
        if "proposal" in manifest:
            proposal = manifest["proposal"]
            path = directory / "proposal.md"
            if digest(path) != proposal["sha256"]:
                raise ValueError("Frozen evaluation proposal checksum mismatch")
            client.set_tag(run.info.run_id, "proposal_path", proposal["wiki_path"])
            client.set_tag(run.info.run_id, "proposal_revision", proposal["git_revision"])
            client.log_artifact(run.info.run_id, str(path), artifact_path="research")
        client.log_artifact(run.info.run_id, str(directory / "manifest.json"), artifact_path="start")
    except BaseException:
        client.set_terminated(run.info.run_id, status="FAILED")
        raise
    return run.info.run_id
