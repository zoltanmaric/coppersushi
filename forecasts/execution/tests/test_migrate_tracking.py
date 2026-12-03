"""Completed-run migration follows the original file inventory."""

import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from mlflow import MlflowClient
import pytest

from forecasts.execution.migrate_tracking import (
    EXPERIMENT, PIXI_FILES, REPRODUCTION_FILES, migrate, restore_execution,
)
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
    import gzip
    from hashlib import sha1
    import tarfile

    monkeypatch.setenv("FORECAST_DATA_ROOT", str(tmp_path))
    source = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'source.db'}")
    target = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'target.db'}")
    experiment = source.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "source").as_uri())
    target.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "target").as_uri())
    forecast_run = "b" * 24
    pathspec = "ForecastEvaluation/123"
    original = source.create_run(experiment, tags={
        "record_type": "execution", "forecast_run": forecast_run, "metaflow_run": pathspec,
    })
    run_id = original.info.run_id
    source.log_dict(run_id, {"run_id": forecast_run}, "execution/manifest.json")
    source.log_text(run_id, "exit status", "execution/evaluation.log")
    source.set_terminated(run_id, status="KILLED")

    local = tmp_path / "runs" / forecast_run
    local.mkdir(parents=True)
    (local / "manifest.json").write_text(json.dumps({"run_id": forecast_run}))
    config = b'{"fixture":true}'
    (local / "config.json").write_bytes(config)
    (local / "partial.parquet").write_bytes(b"partial output")
    flow_root = tmp_path / "metaflow" / ".metaflow" / "ForecastEvaluation"
    task = flow_root / "123" / "_parameters" / "1"
    task.mkdir(parents=True)
    blob = flow_root / "data" / "ab" / ("ab" * 20)
    blob.parent.mkdir(parents=True)
    blob.write_bytes(gzip.compress(b"IncludeFile descriptor"))
    (task / "0.data.json").write_text(json.dumps({"objects": {"config": blob.name}}))
    upload = tmp_path / "metaflow" / "data" / "ForecastEvaluation" / sha1(config).hexdigest()
    upload.parent.mkdir(parents=True)
    upload.write_bytes(gzip.compress(config))

    imported = migrate(source, target, run_id)
    assert target.get_run(imported).info.status == "KILLED"
    assert target.get_run(imported).data.tags["metaflow_config_export"] == "retained"
    upload.unlink()
    (local / "config.json").unlink()
    assert Path(target.download_artifacts(imported, "run/partial.parquet")).read_bytes() == b"partial output"
    with tarfile.open(target.download_artifacts(imported, "metaflow/workflow.tar.gz")) as archive:
        exported = archive.extractfile(f"{pathspec}/parameters/config.json")
        assert exported is not None and exported.read() == config
    assert migrate(source, target, run_id) == imported
