"""Completed-run migration follows the original file inventory."""

from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import rmtree
import subprocess
import sys
import tarfile
from urllib.parse import unquote, urlsplit

from mlflow import MlflowClient
import pytest

from forecasts.execution.migrate_tracking import (
    EXPERIMENT, PIXI_FILES, REPRODUCTION_FILES, migrate, restore_execution,
)
from forecasts.execution.workflow_evidence import _verify_include
from forecasts.provenance import digest


@pytest.mark.parametrize("pixi", [True, False])
def test_incomplete_completed_run_can_recover_on_retry(tmp_path: Path, pixi: bool) -> None:
    source = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'source.db'}")
    target = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'target.db'}")
    experiment = source.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "source").as_uri())
    destination_experiment = target.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "target").as_uri())
    forecast_run = "a" * 24
    original = source.create_run(experiment, tags={"record_type": "execution", "forecast_run": forecast_run})
    run_id = original.info.run_id
    artifacts = tmp_path / "fixture"
    artifacts.mkdir()
    lock = "pixi.lock" if pixi else "requirements-lock.txt"
    runtime = PIXI_FILES if pixi else {lock}
    models = {"models/2026-01-01/reference.json", "models/2026-01-01/prices.cbm"}
    files = REPRODUCTION_FILES | runtime | models
    for name in files:
        path = artifacts / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    hashes = {name: digest(artifacts / name) for name in files}
    manifest = {
        "run_id": forecast_run, "exploratory": False, "artifacts": hashes,
        "lock_sha256": hashes[lock],
        "environment": {"system": "Darwin", "machine": "arm64", "python": "3.14.10", "packages": {}},
    }
    if pixi:
        manifest.update(environment_manager="pixi", project_sha256=hashes["pyproject.toml"], code_sha256=hashes["code.tar"])
    (artifacts / "manifest.json").write_text(json.dumps(manifest))
    for name in files | {"manifest.json"}:
        if name != "predictions.parquet":
            parent = (Path("run") / name).parent.as_posix()
            source.log_artifact(run_id, str(artifacts / name), parent)
    source.set_terminated(run_id)

    with pytest.raises(FileNotFoundError, match="run/predictions.parquet"):
        migrate(source, target, run_id)
    failed, = target.search_runs([destination_experiment])
    assert failed.info.status == "FAILED"
    assert failed.data.tags["migration_verified"] == "false"
    assert "run/predictions.parquet" in failed.data.tags["migration_evidence"]

    source.log_artifact(run_id, str(artifacts / "predictions.parquet"), "run")
    imported = migrate(source, target, run_id)
    assert imported == failed.info.run_id
    assert target.get_run(imported).data.tags["migration_verified"] == "true"
    artifact_root = target.get_run(imported).info.artifact_uri
    (Path(unquote(urlsplit(artifact_root).path)) / "run/predictions.parquet").unlink()
    with pytest.raises(FileNotFoundError, match="run/predictions.parquet"):
        restore_execution(target, forecast_run, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()
    assert migrate(source, target, run_id) == imported
    restore_execution(target, forecast_run, tmp_path / "restored")
    assert (tmp_path / "restored" / "predictions.parquet").read_text() == "predictions.parquet"


def test_killed_legacy_migration_recovers_original_outputs_and_metaflow_config(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORECAST_DATA_ROOT", str(tmp_path))
    source = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'source.db'}")
    target = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'target.db'}")
    experiment = source.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "source").as_uri())
    target.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "target").as_uri())
    forecast_run = "b" * 24
    local = tmp_path / "runs" / forecast_run
    local.mkdir(parents=True)
    (local / "manifest.json").write_text(json.dumps({"run_id": forecast_run}))
    config = b'{"fixture":true}'
    (local / "config.json").write_bytes(config)
    (local / "partial.parquet").write_bytes(b"partial output")
    workflow = tmp_path / "workflow.py"
    workflow.write_text("""from metaflow import FlowSpec, IncludeFile, step

class ForecastEvaluation(FlowSpec):
    config = IncludeFile("config", required=True)

    @step
    def start(self):
        self.next(self.end)

    @step
    def end(self):
        pass

if __name__ == "__main__":
    ForecastEvaluation()
""")
    ids = tmp_path / "run-id"
    env = dict(os.environ, METAFLOW_DEFAULT_METADATA="local", METAFLOW_DEFAULT_DATASTORE="local",
               METAFLOW_DATASTORE_SYSROOT_LOCAL=str(tmp_path / "metaflow"), METAFLOW_USER="forecast-test")

    def launch(config_path: Path) -> str:
        subprocess.run([sys.executable, str(workflow), "run", "--run-id-file", str(ids),
                        "--config", str(config_path)], cwd=tmp_path, env=env, check=True)
        return f"ForecastEvaluation/{ids.read_text().strip()}"

    pathspec = launch(local / "config.json")
    other = tmp_path / "different.json"
    other.write_text('{"different":true}')
    launch(other)
    with pytest.raises(ValueError, match="disagrees with config.json"):
        _verify_include(other.read_bytes(), pathspec)

    original = source.create_run(experiment, tags={
        "record_type": "execution", "forecast_run": forecast_run, "metaflow_run": pathspec,
    })
    run_id = original.info.run_id
    source.log_dict(run_id, {"run_id": forecast_run}, "execution/manifest.json")
    source.log_text(run_id, "exit status", "execution/evaluation.log")
    source.set_terminated(run_id, status="KILLED")

    imported = migrate(source, target, run_id)
    assert target.get_run(imported).info.status == "KILLED"
    assert target.get_run(imported).data.tags["metaflow_config_export"] == "retained"
    assert target.get_run(imported).data.tags["metaflow_config_sha256"] == sha256(config).hexdigest()
    target.delete_tag(imported, "metaflow_config_sha256")
    assert migrate(source, target, run_id) == imported
    assert target.get_run(imported).data.tags["metaflow_config_sha256"] == sha256(config).hexdigest()
    rmtree(tmp_path / "metaflow")
    (local / "config.json").unlink()
    assert Path(target.download_artifacts(imported, "run/partial.parquet")).read_bytes() == b"partial output"
    with tarfile.open(target.download_artifacts(imported, "metaflow/workflow.tar.gz")) as archive:
        exported = archive.extractfile(f"{pathspec}/parameters/config.json")
        assert exported is not None and exported.read() == config
    assert migrate(source, target, run_id) == imported


def test_reimport_recovers_partial_outputs_even_with_tracked_config(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORECAST_DATA_ROOT", str(tmp_path))
    source = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'source.db'}")
    target = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'target.db'}")
    experiment = source.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "source").as_uri())
    target.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "target").as_uri())
    forecast_run = "c" * 24
    original = source.create_run(experiment, tags={"record_type": "execution", "forecast_run": forecast_run})
    run_id = original.info.run_id
    config = '{"fixture":true}'
    source.log_text(run_id, config, "run/config.json")
    source.set_terminated(run_id, status="KILLED")
    imported = migrate(source, target, run_id)
    assert {item.path for item in target.list_artifacts(imported, "run")} == {"run/config.json"}

    local = tmp_path / "runs" / forecast_run
    local.mkdir(parents=True)
    (local / "manifest.json").write_text(json.dumps({"run_id": forecast_run}))
    (local / "config.json").write_text(config)
    (local / "partial.parquet").write_bytes(b"partial output")
    assert migrate(source, target, run_id) == imported
    rmtree(local)
    assert Path(target.download_artifacts(imported, "run/partial.parquet")).read_bytes() == b"partial output"
    assert target.get_run(imported).info.status == "KILLED"
    assert migrate(source, target, run_id) == imported
