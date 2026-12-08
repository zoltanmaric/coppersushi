"""Standalone Viz previews follow one published Kedro session, including after another fit."""
from typing import TypedDict
import json
from pathlib import Path
import shutil

from kedro.framework.project import configure_project
from kedro.io import DatasetError, Version
from kedro_viz.integrations.kedro.data_loader import load_data  # type: ignore[import-untyped]
import polars as pl
import pytest

from forecasts.catalog import PROJECT
from forecasts.inputs.tests.test_snapshot import write_snapshot
from forecasts.datasets import StandaloneFitComponent, StandaloneFitSelection, StandaloneForecastTable, StandaloneTrainingTable


class FitSelectionOptions(TypedDict):
    filename: str
    filepath: str
    config_path: str
    delivery_date: str
    fit_version: str | None
    snapshot_path: str


def test_standalone_training_preview_and_stats_follow_the_selected_fit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "forecasts"
    project.mkdir()
    shutil.copy(PROJECT / "pyproject.toml", project)
    shutil.copytree(PROJECT / "conf", project / "conf")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FORECAST_PUBLISHED_FIT", raising=False)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    manifest = write_snapshot(snapshot)
    monkeypatch.setenv("FORECAST_SNAPSHOT", str(snapshot))
    config_path = tmp_path / "settings.json"
    config = json.loads((PROJECT / "run-config.json").read_bytes())
    config["snapshot_id"] = manifest["snapshot_id"]
    config_path.write_text(json.dumps(config))
    monkeypatch.setenv("FORECAST_RUN_CONFIG", str(config_path))
    store = project / "data/fits/monthly_fit"
    labels = project / "data/training/fit_labels.parquet"
    final = project / "data/issues/2026-09-30/final_forecast.parquet"
    selection: FitSelectionOptions = {"filename": str(final), "filepath": str(store), "config_path": str(config_path), "delivery_date": "2026-09-30", "fit_version": None,
                 "snapshot_path": str(snapshot)}
    window = {"start": config["train_start"], "end_exclusive": "2026-09-01"}
    for version, count in [("A", 2), ("B", 3)]:
        bundle = store / version / store.name
        bundle.mkdir(parents=True)
        (bundle / "manifest.json").write_text(json.dumps({"training_window": window, "config": config,
                                                         "training_prices_sha256": manifest["files"]["prices"]["sha256"]}))
        (bundle / "reference.json").write_text(json.dumps({"fit": version}))
        table = StandaloneTrainingTable(str(labels), "parquet", Version(None, version), dict(selection), {})
        table.save(pl.DataFrame({"n": range(count)}))
    with pytest.raises(FileNotFoundError, match="Set FORECAST_PUBLISHED_FIT"):
        StandaloneFitSelection(**selection).bundle()
    explicit_selection = selection.copy()
    explicit_selection["fit_version"] = "B"
    assert StandaloneFitSelection(**explicit_selection).bundle() == store / "B" / store.name
    final.parent.mkdir(parents=True)
    pl.DataFrame({"fit_id": ["A"], "value": [42.]}).write_parquet(final)

    for pinned, expected, rows in [(None, "A", 2), ("B", "B", 3)]:
        if pinned:
            monkeypatch.setenv("FORECAST_PUBLISHED_FIT", pinned)
        catalog, _, extras = load_data(project, include_hooks=True)
        training = catalog["train_model_version.training_price_actuals"]
        component = catalog["train_model_version.seasonal_reference"]
        issued = catalog["inference.day_ahead_forecasts"]
        assert isinstance(training, StandaloneTrainingTable)
        assert isinstance(component, StandaloneFitComponent)
        assert isinstance(issued, StandaloneForecastTable)
        assert extras["train_model_version.training_price_actuals"].stats["rows"] == rows
        assert len(training.preview()["data"]) == rows
        assert json.loads(component.preview()) == {"model_version_id": expected, "seasonal_reference": {"fit": expected}}
        assert issued.preview()["data"] == ([["A", "B"]] if pinned else [["A", 42.]])
        assert bool(extras.get("inference.day_ahead_forecasts")) is (pinned is None)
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
    from forecasts.datasets import PublishedFitDataset, StandaloneFitSelection
    from forecasts.pipeline_registry import register_pipelines

    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    manifest = write_snapshot(snapshot)
    settings = json.loads((PROJECT / "run-config.json").read_bytes())
    config = tmp_path / "config.json"
    config.write_text(json.dumps(settings))
    catalog = forecast_catalog({"snapshot_path": str(snapshot), "config_path": str(config)})
    configure_project("forecasts")
    graphs = register_pipelines()
    for pipeline in ["training", "inference"]:
        consumers = graphs[pipeline].only_nodes_with_inputs("price_history")
        select = next(n for n in consumers.nodes if n.func.__name__ == "select_prices_at_cutoffs")
        graph = consumers.only_nodes(select.name)
        inputs: dict[str, AbstractDataset] = {name: MemoryDataset(data=object()) for name in graph.inputs()}
        inputs["price_history"] = catalog["price_history"]
        with pytest.raises(DatasetError, match="configured input snapshot"):
            SequentialRunner().run(graph, DataCatalog(inputs))

    settings["snapshot_id"] = manifest["snapshot_id"]
    config.write_text(json.dumps(settings))
    fit_store = tmp_path / "fits"
    path = fit_store / "legacy" / fit_store.name
    path.mkdir(parents=True)
    (path / "manifest.json").write_text(json.dumps({"config": settings, "fit_day": "2026-09-01"}))
    selection: FitSelectionOptions = {"filename": str(tmp_path / "final.parquet"), "filepath": str(fit_store), "snapshot_path": str(snapshot), "config_path": str(config),
                 "delivery_date": "2026-09-30", "fit_version": "legacy"}
    # Even a matching snapshot ID in the old manifest cannot vouch for a different price table.
    with pytest.raises(DatasetError, match="training prices differ"):
        PublishedFitDataset(str(fit_store), Version("legacy", None), dict(selection)).load()
    with pytest.raises(DatasetError, match="training prices differ"):
        StandaloneFitSelection(**selection).bundle()


def test_selective_restarts_reject_rows_from_another_valid_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import patch
    from kedro.io import DataCatalog, DatasetError, MemoryDataset
    from kedro.runner import SequentialRunner
    from forecasts.catalog import forecast_catalog
    from forecasts.inputs.tests.test_snapshot import history
    from forecasts.pipeline_registry import register_pipelines

    monkeypatch.chdir(tmp_path)
    settings = json.loads((PROJECT / "run-config.json").read_bytes())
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
    for name in ("train_model_version.training_examples", "inference.day_ahead_features"):
        old.save(name, pl.DataFrame({"value": [1.0]}))
    earlier = forecast_catalog({"snapshot_path": str(first), "config_path": str(config), "delivery_date": "2026-02-01"})
    with pytest.raises(DatasetError, match=r"does not match training\.end_exclusive"):
        earlier.load("train_model_version.training_examples")
    same_window = forecast_catalog({"snapshot_path": str(first), "config_path": str(config), "delivery_date": "2026-09-10"})
    assert same_window.load("train_model_version.training_examples")["value"].to_list() == [1.0]
    settings["snapshot_id"] = corrected["snapshot_id"]
    config.write_text(json.dumps(settings))
    selected = forecast_catalog({"snapshot_path": str(second), "config_path": str(config)})
    configure_project("forecasts")
    graphs = register_pipelines()
    for graph, retained in [(graphs["training"].only_nodes_with_outputs("train_model_version.price_models"),
                             "train_model_version.training_examples"),
                            (graphs["inference"].only_nodes_with_outputs("inference.day_ahead_forecasts"), "inference.day_ahead_features")]:
        inputs = {name: selected[name] if name == retained else MemoryDataset(data=object()) for name in graph.inputs()}
        with pytest.raises(DatasetError, match=r"does not match forecast\.snapshot_id"):
            SequentialRunner().run(graph, DataCatalog(inputs))


def test_delivery_feature_restart_requires_the_requested_coverage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forecasts.catalog import forecast_catalog

    monkeypatch.chdir(tmp_path)
    relaxed = forecast_catalog({"require_complete": False})
    strict = forecast_catalog({})
    name = "inference.day_ahead_features"
    relaxed.save(name, pl.DataFrame({"n": [42]}))
    from forecasts.hooks import ReplayStatsHook
    hook = ReplayStatsHook()
    hook.stats_path = tmp_path / "stats.json"
    hook.after_catalog_created(relaxed)
    assert json.loads(hook.stats_path.read_bytes())[name]["rows"] == 1
    hook.after_catalog_created(strict)
    assert name not in json.loads(hook.stats_path.read_bytes())
    assert relaxed.load(name)["n"].item() == 42
    with pytest.raises(DatasetError, match=r"does not match forecast\.require_complete=true"):
        strict.load(name)


def test_selective_training_retains_its_pinned_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kedro.io import DataCatalog
    from forecasts.catalog import forecast_catalog
    from forecasts.hooks import RetainTrainingInputsHook
    from forecasts.pipeline_registry import register_pipelines

    monkeypatch.chdir(tmp_path)
    configure_project("forecasts")
    graph = register_pipelines()["training"]
    restarted = graph.only_nodes(*[node.name for node in graph.nodes if node.func.__name__ in
                                   {"resolve_training_window", "train_price_models", "calibrate_seasonal_reference", "assemble_model_version"}])
    names = ("train_model_version.training_examples", "train_model_version.training_price_actuals")
    catalog = forecast_catalog({})
    definitions = catalog.to_config()[0]
    config = {name: definitions[name] for name in names}
    for version, value in [("A", 42), ("B", 88)]:
        previous = DataCatalog.from_config(config, save_version=version)
        for name in names:
            previous.save(name, pl.DataFrame({"n": [value]}))

    current = DataCatalog.from_config(config, load_versions={name: "A" for name in names}, save_version="C")
    RetainTrainingInputsHook().before_pipeline_run(restarted, current)
    inspect = DataCatalog.from_config(config, load_versions={name: "C" for name in names})
    for name in names:
        assert inspect.load(name)["n"].item() == 42


def test_coverage_binding_uses_merged_kedro_parameters(tmp_path: Path) -> None:
    from forecasts.catalog import CONFIG_LOADER_ARGS, ReplayConfigLoader

    conf = tmp_path / "conf"
    shutil.copytree(PROJECT / "conf", conf)
    (conf / "local").mkdir(exist_ok=True)
    (conf / "local/parameters.yml").write_text("require_complete: false\n")
    for overrides, expected in [({}, False), ({"require_complete": True}, True)]:
        loader = ReplayConfigLoader(str(conf), env="local", runtime_params=overrides, **CONFIG_LOADER_ARGS)
        assert loader["parameters"]["require_complete"] is expected
        assert loader["catalog"]["inference.day_ahead_features"]["require_complete"] is expected


def test_catalog_and_stock_nodes_share_yaml_and_cli_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kedro.framework.session import KedroSession
    from kedro.framework.startup import bootstrap_project
    from forecasts.model.features import build_day_ahead_price_features, build_feature_requests
    from forecasts.tests.test_evaluation import config as sample_config, history as full_history
    from unittest.mock import patch

    project = tmp_path / "forecasts"
    shutil.copytree(PROJECT / "conf", project / "conf")
    shutil.copyfile(PROJECT / "pyproject.toml", project / "pyproject.toml")
    local = project / "conf/local"
    local.mkdir(exist_ok=True)
    monkeypatch.chdir(project)
    monkeypatch.setenv("KEDRO_DISABLE_TELEMETRY", "1")
    bootstrap_project(project)
    for name, delivery_day, price in (("yaml", "2026-03-29", -71.), ("cli", "2025-10-26", -39.)):
        snapshot = tmp_path / name
        snapshot.mkdir()
        sample = sample_config()
        records = full_history(sample.history_start, sample.end_exclusive)
        records["prices"][0]["price_eur_mwh"] = price
        with patch("forecasts.inputs.tests.test_snapshot.history", return_value=records):
            snapshot_manifest = write_snapshot(snapshot)
        settings = sample.to_dict()
        settings["snapshot_id"] = snapshot_manifest["snapshot_id"]
        config = tmp_path / f"{name}.json"
        config.write_text(json.dumps(settings))
        output = tmp_path / f"{name}-output"
        binding = dict(delivery_date=delivery_day, snapshot_path=str(snapshot), config_path=str(config),
                       backtest_output=str(output))
        if name == "yaml":
            (local / "parameters.yml").write_text(json.dumps(binding))
        with KedroSession.create(project_path=project, env="local", runtime_params=binding if name == "cli" else {}) as session:
            assert isinstance(session, KedroSession)
            context = session.load_context()
            prices = context.catalog.load("price_history")
            assert price in prices["price_eur_mwh"]
            requests = build_feature_requests(sample.history_start, sample.end_exclusive, complete_from=sample.train_start)
            features = build_day_ahead_price_features(prices, requests)
            context.catalog.save("backtest.day_ahead_features", features)
            with pytest.raises(DatasetError, match="schema or row count differs"):
                context.catalog.save("backtest.day_ahead_features", features.head(96))
            config.write_text(json.dumps({**settings, "reference_min_errors": sample.reference_min_errors + 1}))
            with pytest.raises(DatasetError, match="Different run settings"):
                context.catalog.save("backtest.day_ahead_features", features)
            config.write_text(json.dumps(settings))
            session.run(pipeline_names=["inference"], to_outputs=["inference.delivery_intervals"])
        assert pl.read_parquet(output / "features.parquet").equals(features)
        rows = pl.read_parquet(project / f"data/issues/{delivery_day}/delivery_quarters.parquet")
        assert rows["delivery_date"].dt.to_string().unique().to_list() == [delivery_day]
        assert rows.height == (92 if name == "yaml" else 100)


def test_published_fit_checks_saved_artifacts_before_reload_or_preview(tmp_path: Path) -> None:
    from datetime import date
    from catboost import CatBoostRegressor
    from forecasts.config import RunConfig
    from forecasts.datasets import PublishedFitDataset
    from forecasts.model.contracts import Reference
    from forecasts.training.fit import ModelFit, model_artifact_names
    from forecasts.model.window import required_training_window
    from forecasts.provenance import digest

    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    manifest = write_snapshot(snapshot)
    settings = json.loads((PROJECT / "run-config.json").read_bytes())
    settings["snapshot_id"] = manifest["snapshot_id"]
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps(settings))
    config = RunConfig.from_dict(settings)
    day = date(2026, 9, 30)
    store = tmp_path / "fit"
    selection: FitSelectionOptions = {"filename": str(tmp_path / "unused.parquet"), "filepath": str(store), "config_path": str(cfg),
                 "delivery_date": day.isoformat(), "fit_version": "accepted", "snapshot_path": str(snapshot)}
    publisher = PublishedFitDataset(str(store), Version(None, "accepted"), dict(selection))
    model = CatBoostRegressor(iterations=2, allow_writing_files=False, verbose=False).fit([[1.], [2.]], [3., 4.])
    reference: Reference = {"medians": {}, "offsets": [0.] * len(config.quantiles), "calibration_rows": 0, "excluded_rows": 0}
    publisher.save(ModelFit({"prices": model}, reference, required_training_window(day, config.train_start), config))
    reader = PublishedFitDataset(str(store), Version("accepted", None), dict(selection))
    bundle = store / "accepted" / store.name
    version = reader.load().model_version_id
    assert version.startswith("2026-09-01-de-lu-day-ahead-")
    assert PublishedFitDataset(str(store), Version(version, None), dict(selection)).load().model_version_id == version
    recorded = json.loads(reader.preview())["files_sha256"]
    assert recorded == {name: digest(bundle / name) for name in model_artifact_names(config)}
    for name in recorded:
        artifact = bundle / name
        original = artifact.read_bytes()
        artifact.write_bytes(original + b"changed")
        for consume in (reader.load, reader.preview):
            with pytest.raises(DatasetError, match=rf"checksum mismatch for {name}"):
                consume()
        artifact.write_bytes(original)

    # The previous schema used the Kedro version key and stored the artifact hashes and window.
    saved_manifest = json.loads((bundle / "manifest.json").read_bytes())
    for key in ("model_fingerprint", "model_version_id", "training_rows", "published_at"):
        del saved_manifest[key]
    (bundle / "manifest.json").write_text(json.dumps(saved_manifest))
    assert reader.load().model_version_id == version
    assert json.loads(reader.preview())["model_version_id"] == version
    semantic_reader = PublishedFitDataset(str(store), Version(version, None), dict(selection))
    assert semantic_reader.load().model_version_id == version

    # A directory named after another version cannot override its verified contents.
    wrong_version = version[:-1] + ("0" if version[-1] != "0" else "1")
    (store / "accepted").rename(store / wrong_version)
    wrong_pin = PublishedFitDataset(str(store), Version(wrong_version, None), dict(selection))
    with pytest.raises(DatasetError, match="Unknown or ambiguous model version"):
        wrong_pin.load()
