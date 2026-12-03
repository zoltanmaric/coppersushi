"""Completed-run migration follows the original file inventory."""

import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from mlflow import MlflowClient
import pytest

from forecasts.execution.migrate_tracking import EXPERIMENT, REPRODUCTION_FILES, migrate, restore_execution
from forecasts.provenance import digest


def test_incomplete_completed_run_can_recover_on_retry(tmp_path: Path) -> None:
    source = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'source.db'}")
    target = MlflowClient(tracking_uri=f"sqlite:///{tmp_path / 'target.db'}")
    experiment = source.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "source").as_uri())
    destination_experiment = target.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "target").as_uri())
    forecast_run = "a" * 24
    original = source.create_run(experiment, tags={"record_type": "execution", "forecast_run": forecast_run})
    run_id = original.info.run_id
    artifacts = tmp_path / "fixture"
    artifacts.mkdir()
    for name in REPRODUCTION_FILES:
        (artifacts / name).write_text(name)
    (artifacts / "manifest.json").write_text(json.dumps({
        "run_id": forecast_run, "artifacts": {name: digest(artifacts / name) for name in REPRODUCTION_FILES},
    }))
    for path in artifacts.iterdir():
        if path.name != "predictions.parquet":
            source.log_artifact(run_id, str(path), "run")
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
