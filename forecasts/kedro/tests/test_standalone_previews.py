"""Standalone Viz previews follow one published Kedro session, including after another fit."""
import json
from pathlib import Path
import shutil

from kedro.io import DatasetError, Version
from kedro_viz.integrations.kedro.data_loader import load_data  # type: ignore[import-untyped]
import polars as pl
import pytest

from forecasts.catalog import PROJECT
from forecasts.inputs.tests.test_snapshot import write_snapshot
from forecasts.kedro.price_flow.datasets import StandaloneFitComponent, StandaloneFitSelection, StandaloneForecastTable, StandaloneTrainingTable


def test_standalone_training_preview_and_stats_follow_the_selected_fit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "kedro"
    project.mkdir()
    shutil.copy(PROJECT / "pyproject.toml", project)
    shutil.copytree(PROJECT / "conf", project / "conf")
    shutil.copytree(PROJECT / "price_flow", project / "price_flow")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FORECAST_PUBLISHED_FIT", raising=False)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    manifest = write_snapshot(snapshot)
    monkeypatch.setenv("FORECAST_SNAPSHOT", str(snapshot))
    config_path = tmp_path / "settings.json"
    config = json.loads((PROJECT.parent / "run-config.json").read_bytes())
    config["snapshot_id"] = manifest["snapshot_id"]
    config_path.write_text(json.dumps(config))
    monkeypatch.setenv("FORECAST_RUN_CONFIG", str(config_path))
    store = project / "data/fits/monthly_fit"
    labels = project / "data/training/fit_labels.parquet"
    final = project / "data/issues/2026-09-30/final_forecast.parquet"
    selection = {"filename": str(final), "filepath": str(store), "config_path": str(config_path), "delivery_date": "2026-09-30", "fit_version": None,
                 "snapshot_path": str(snapshot)}
    window = {"start": config["train_start"], "end_exclusive": "2026-09-01"}
    for version, count in [("A", 2), ("B", 3)]:
        bundle = store / version / store.name
        bundle.mkdir(parents=True)
        (bundle / "manifest.json").write_text(json.dumps({"training_window": window, "config": config,
                                                         "training_prices_sha256": manifest["files"]["prices"]["sha256"]}))
        (bundle / "reference.json").write_text(json.dumps({"fit": version}))
        table = StandaloneTrainingTable(str(labels), "parquet", Version(None, version), selection, {})
        table.save(pl.DataFrame({"n": range(count)}))
    with pytest.raises(FileNotFoundError, match="Set FORECAST_PUBLISHED_FIT"):
        StandaloneFitSelection(**selection).bundle()
    assert StandaloneFitSelection(**{**selection, "fit_version": "B"}).bundle() == store / "B" / store.name
    final.parent.mkdir(parents=True)
    pl.DataFrame({"fit_id": ["A"], "value": [42.]}).write_parquet(final)

    for pinned, expected, rows in [(None, "A", 2), ("B", "B", 3)]:
        if pinned:
            monkeypatch.setenv("FORECAST_PUBLISHED_FIT", pinned)
        catalog, _, extras = load_data(project, include_hooks=True)
        training = catalog["train_archive_fit.fit_labels"]
        component = catalog["train_archive_fit.seasonal_reference"]
        issued = catalog["final_forecast"]
        assert isinstance(training, StandaloneTrainingTable)
        assert isinstance(component, StandaloneFitComponent)
        assert isinstance(issued, StandaloneForecastTable)
        assert extras["train_archive_fit.fit_labels"].stats["rows"] == rows
        assert len(training.preview()["data"]) == rows
        assert json.loads(component.preview()) == {"fit_id": expected, "seasonal_reference": {"fit": expected}}
        assert issued.preview()["data"] == ([["A", "B"]] if pinned else [["A", 42.]])
        assert bool(extras.get("final_forecast")) is (pinned is None)
    pl.DataFrame({"fit_id": ["A", "B"]}).write_parquet(final)
    with pytest.raises(DatasetError, match="one issuing fit ID"):
        StandaloneFitSelection(**selection).bundle()
    catalog, _, _ = load_data(project, include_hooks=True, extra_params={"delivery_date": "2026-08-31"})
    wrong_window = catalog["training_window"]
    assert isinstance(wrong_window, StandaloneFitComponent)
    with pytest.raises(DatasetError, match="Published fit B does not match"):
        wrong_window.preview()


def test_named_jobs_require_the_verified_snapshot_and_reject_unbound_legacy_fit(tmp_path: Path) -> None:
    from kedro.io import AbstractDataset, DataCatalog, DatasetError, MemoryDataset
    from kedro.runner import SequentialRunner
    from forecasts.catalog import forecast_catalog
    from forecasts.kedro.price_flow.datasets import PublishedFitDataset, StandaloneFitSelection
    from forecasts.kedro.price_flow.pipeline_registry import register_pipelines

    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    manifest = write_snapshot(snapshot)
    settings = json.loads((PROJECT.parent / "run-config.json").read_bytes())
    config = tmp_path / "config.json"
    config.write_text(json.dumps(settings))
    catalog = forecast_catalog({"snapshot_path": str(snapshot), "config_path": str(config)})
    graphs = register_pipelines()
    for pipeline in ["training", "inference"]:
        consumers = graphs[pipeline].only_nodes_with_inputs("verified_price_snapshot")
        select = next(n for n in consumers.nodes if n.func.__name__ == "select_prices_at_cutoffs")
        graph = consumers.only_nodes(select.name)
        inputs: dict[str, AbstractDataset] = {name: MemoryDataset(data=object()) for name in graph.inputs()}
        inputs["verified_price_snapshot"] = catalog["verified_price_snapshot"]
        with pytest.raises(DatasetError, match="configured input snapshot"):
            SequentialRunner().run(graph, DataCatalog(inputs))

    settings["snapshot_id"] = manifest["snapshot_id"]
    config.write_text(json.dumps(settings))
    fit_store = tmp_path / "fits"
    path = fit_store / "legacy" / fit_store.name
    path.mkdir(parents=True)
    (path / "manifest.json").write_text(json.dumps({"config": settings, "fit_day": "2026-09-01"}))
    selection = {"filename": str(tmp_path / "final.parquet"), "filepath": str(fit_store), "snapshot_path": str(snapshot), "config_path": str(config),
                 "delivery_date": "2026-09-30", "fit_version": "legacy"}
    # Even a matching snapshot ID in the old manifest cannot vouch for a different price table.
    with pytest.raises(DatasetError, match="training prices differ"):
        PublishedFitDataset(str(fit_store), Version("legacy", None), selection).load()
    with pytest.raises(DatasetError, match="training prices differ"):
        StandaloneFitSelection(**selection).bundle()


def test_selective_restarts_reject_rows_from_another_valid_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import patch
    from kedro.io import DataCatalog, DatasetError, MemoryDataset
    from kedro.runner import SequentialRunner
    from forecasts.catalog import forecast_catalog
    from forecasts.inputs.tests.test_snapshot import history
    from forecasts.kedro.price_flow.pipeline_registry import register_pipelines

    monkeypatch.chdir(tmp_path)
    settings = json.loads((PROJECT.parent / "run-config.json").read_bytes())
    config = tmp_path / "config.json"
    first, second = tmp_path / "original", tmp_path / "corrected"
    first.mkdir()
    second.mkdir()
    original = write_snapshot(first)
    corrected_rows = history()
    corrected_rows["prices"][0]["price_eur_mwh"] = -4242.0
    with patch("forecasts.inputs.tests.test_snapshot.history", return_value=corrected_rows):
        corrected = write_snapshot(second)
    assert original["files"]["prices"]["sha256"] != corrected["files"]["prices"]["sha256"]
    settings["snapshot_id"] = original["snapshot_id"]
    config.write_text(json.dumps(settings))
    old = forecast_catalog({"snapshot_path": str(first), "config_path": str(config)})
    # A previous completed producer left both a versioned training table and a delivery-day table.
    for name in ("train_archive_fit.training_rows", "requested_price_features"):
        old.save(name, pl.DataFrame({"value": [1.0]}))
    earlier = forecast_catalog({"snapshot_path": str(first), "config_path": str(config), "delivery_date": "2026-02-01"})
    with pytest.raises(DatasetError, match=r"does not match training\.end_exclusive"):
        earlier.load("train_archive_fit.training_rows")
    same_window = forecast_catalog({"snapshot_path": str(first), "config_path": str(config), "delivery_date": "2026-09-10"})
    assert same_window.load("train_archive_fit.training_rows")["value"].to_list() == [1.0]
    settings["snapshot_id"] = corrected["snapshot_id"]
    config.write_text(json.dumps(settings))
    selected = forecast_catalog({"snapshot_path": str(second), "config_path": str(config)})
    graphs = register_pipelines()
    for graph, retained in [(graphs["training"].only_nodes_with_outputs("train_archive_fit.fitted_models"),
                             "train_archive_fit.training_rows"),
                            (graphs["inference"].only_nodes_with_outputs("final_forecast"), "requested_price_features")]:
        inputs = {name: selected[name] if name == retained else MemoryDataset(data=object()) for name in graph.inputs()}
        with pytest.raises(DatasetError, match=r"does not match forecast\.snapshot_id"):
            SequentialRunner().run(graph, DataCatalog(inputs))
