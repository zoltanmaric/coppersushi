"""Partial stock runs must never mix previously saved backtest settings or snapshots."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
from unittest.mock import patch

from kedro.framework.session import KedroSession
from kedro.framework.startup import bootstrap_project
import pytest
import polars as pl

from forecasts.catalog import PROJECT
from forecasts.config import RunConfig, SnapshotId
from forecasts.run_directory import bind_run_config
from forecasts.tests.test_evaluation import config, history, reader
from forecasts.evaluation.workflow import evaluate
from forecasts.inputs.tests.test_snapshot import write_snapshot
from forecasts.provenance import digest


def test_pinned_partial_runs_verify_settings_before_reusing_or_replacing_features(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "forecasts"
    shutil.copytree(PROJECT / "conf", project / "conf")
    shutil.copyfile(PROJECT / "pyproject.toml", project / "pyproject.toml")
    bootstrap_project(project)
    monkeypatch.chdir(project)
    monkeypatch.setenv("KEDRO_DISABLE_TELEMETRY", "1")
    settings = config()
    records = history(settings.history_start, settings.end_exclusive)
    output = tmp_path / "evaluation"
    config_path = tmp_path / "settings.json"
    snapshots = []
    for name in ("original", "revised"):
        directory = tmp_path / name
        directory.mkdir()
        with patch("forecasts.inputs.tests.test_snapshot.history", return_value=records):
            snapshot = write_snapshot(directory)
        snapshots.append((directory, replace(settings, snapshot_id=SnapshotId(snapshot["snapshot_id"]))))
        records["prices"][0]["price_eur_mwh"] += 1.0

    def run(snapshot: Path, settings: RunConfig, **selection: list[str]) -> None:
        config_path.write_text(json.dumps(settings.to_dict()))
        params = dict(snapshot_path=str(snapshot), config_path=str(config_path), backtest_output=str(output))
        if selection.get("pipeline_names") == ["evaluate_model_versions"]:
            params["restore_models"] = str(tmp_path / "source-run" / "models")
        with KedroSession.create(project_path=project, runtime_params=params) as session:
            session.run(**selection)

    original, bound = snapshots[0]
    run(original, bound, to_outputs=["backtest.day_ahead_features"])
    table = output / "features.parquet"
    before = table.stat().st_mtime_ns, digest(table)
    for snapshot, changed in (snapshots[1], (original, replace(bound, reference_min_errors=bound.reference_min_errors + 1))):
        for selection in ({"to_outputs": ["backtest.day_ahead_features"]},
                          {"from_inputs": ["backtest.day_ahead_features"], "to_outputs": ["forecast_day_ahead_prices.evaluation_features"]}):
            with pytest.raises(ValueError, match="Different run settings or snapshot"):
                run(snapshot, changed, **selection)
        with pytest.raises(ValueError, match="Different run settings or snapshot"):
            run(snapshot, changed, pipeline_names=["evaluate_model_versions"],
                to_outputs=["forecast_day_ahead_prices.evaluation_features"])
        with pytest.raises(ValueError, match="Different run settings or snapshot"):
            evaluate(reader(records), changed, output)
    assert (table.stat().st_mtime_ns, digest(table)) == before
    assert not (output / "forecast_quarters.parquet").exists()
    run(original, bound, from_inputs=["backtest.day_ahead_features"], to_outputs=["forecast_day_ahead_prices.evaluation_features"])
    assert (output / "forecast_quarters.parquet").is_file()

    example_port = "train_model_versions.training_examples_by_window"
    labels_port = "train_model_versions.training_price_actuals_by_window"
    run(original, bound, to_outputs=[example_port])
    for name, folder, column in ((example_port, "training_rows", "target"), (labels_port, "fit_labels", "price_eur_mwh")):
        path = next((output / folder).glob("*.parquet"))
        pl.read_parquet(path).with_columns((pl.col(column) + 10).alias(column)).write_parquet(path)
        with pytest.raises(ValueError, match="Recompute training partitions"):
            run(original, bound, from_inputs=[name], to_outputs=["published_model_versions"])
        assert not (output / "models").exists()


def test_existing_output_without_settings_cannot_be_claimed(tmp_path: Path) -> None:
    (tmp_path / "features.parquet").touch()
    with pytest.raises(ValueError, match="producing settings"):
        bind_run_config(tmp_path, config())
    assert not (tmp_path / "config.json").exists()


def test_original_config_representation_still_binds_its_saved_run(tmp_path: Path) -> None:
    settings = config()
    original = settings.to_dict()
    del original["features"]
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(original, indent=2))
    (tmp_path / "features.parquet").touch()
    before = digest(config_path)
    bind_run_config(tmp_path, settings)
    assert digest(config_path) == before
