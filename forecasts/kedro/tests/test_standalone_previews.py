"""Standalone Viz previews follow one published Kedro session, including after another fit."""
import json
from pathlib import Path
import shutil

from kedro.io import Version
from kedro_viz.integrations.kedro.data_loader import load_data  # type: ignore[import-untyped]
import polars as pl
import pytest

from forecasts.catalog import PROJECT
from forecasts.kedro.price_flow.datasets import StandaloneFitComponent, StandaloneForecastTable, StandaloneTrainingTable


def test_standalone_training_preview_and_stats_follow_the_selected_fit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "kedro"
    project.mkdir()
    shutil.copy(PROJECT / "pyproject.toml", project)
    shutil.copytree(PROJECT / "conf", project / "conf")
    shutil.copytree(PROJECT / "price_flow", project / "price_flow")
    monkeypatch.chdir(project)
    monkeypatch.delenv("FORECAST_PUBLISHED_FIT", raising=False)
    config_path = PROJECT.parent / "run-config.json"
    monkeypatch.setenv("FORECAST_RUN_CONFIG", str(config_path))
    config = json.loads(config_path.read_bytes())
    store = project / "data/fits/monthly_fit"
    labels = project / "data/training/fit_labels.parquet"
    selection = {"filepath": str(store), "config_path": str(config_path), "delivery_date": "2026-09-30", "fit_version": None}
    window = {"start": config["train_start"], "end_exclusive": "2026-09-01"}
    for version, count in [("A", 2), ("B", 3)]:
        bundle = store / version / store.name
        bundle.mkdir(parents=True)
        (bundle / "manifest.json").write_text(json.dumps({"training_window": window, "config": config}))
        (bundle / "reference.json").write_text(json.dumps({"fit": version}))
        table = StandaloneTrainingTable(str(labels), "parquet", Version(None, version), selection, {})
        table.save(pl.DataFrame({"n": range(count)}))
    final = project / "data/issues/2026-09-30/final_forecast.parquet"
    final.parent.mkdir(parents=True)
    pl.DataFrame({"fit_id": ["A"], "value": [42.]}).write_parquet(final)

    for pinned, expected, rows in [(None, "B", 3), ("A", "A", 2)]:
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
        assert issued.preview()["data"] == ([["A", "B"]] if not pinned else [["A", 42.]])
        assert bool(extras.get("final_forecast")) is bool(pinned)
    catalog, _, _ = load_data(project, include_hooks=True, extra_params={"delivery_date": "2026-08-31"})
    wrong_window = catalog["training_window"]
    assert isinstance(wrong_window, StandaloneFitComponent)
    with pytest.raises(FileNotFoundError, match="No matching published fit A"):
        wrong_window.preview()
