"""The stock Viz loader must report the selected output directory on startup."""
from pathlib import Path
import shutil

from kedro_viz.integrations.kedro.data_loader import load_data  # type: ignore[import-untyped]
import polars as pl
import pytest

from forecasts.catalog import PROJECT


def test_viz_switches_statistics_without_changing_execution_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "forecasts"
    project.mkdir()
    shutil.copy(PROJECT / "pyproject.toml", project)
    shutil.copytree(PROJECT / "conf", project / "conf")
    monkeypatch.chdir(project)
    history = project / ".viz" / "kedro_pipeline_events.json"
    history.parent.mkdir()
    shutil.copy(PROJECT / ".viz" / "styles.json", history.parent)
    history.write_bytes(b'[{"event":"before_pipeline_run"}]')
    corrupt = project / "data/issues/2026-09-30/calendar_features.parquet"
    corrupt.parent.mkdir(parents=True)
    corrupt.write_bytes(b"invalid parquet footer")
    corrupt_forecast = project / "data/issues/2026-09-30/final_forecast.parquet"
    corrupt_forecast.parent.mkdir(parents=True, exist_ok=True)
    corrupt_forecast.write_bytes(b"invalid parquet footer")
    for output, rows in [(tmp_path / "long", 3), (tmp_path / "short", 1), (tmp_path / "empty", 0)]:
        output.mkdir()
        if rows:
            pl.DataFrame({"price": range(rows)}).write_parquet(output / "evaluation_predictions.parquet")
            pl.DataFrame({"price": range(rows)}).write_parquet(output / "features.parquet")
        monkeypatch.setenv("FORECAST_BACKTEST_OUTPUT", str(output))
        _, _, extras = load_data(project, include_hooks=True)
        if rows:
            assert extras["backtest.day_ahead_forecasts"].stats["rows"] == rows
            for name in ("backtest.day_ahead_features", "stored_day_ahead_features"):
                assert extras[name].stats == {"rows": rows, "columns": 1, "file_size": (output / "features.parquet").stat().st_size}
        else:
            entry = extras.get("backtest.day_ahead_forecasts")
            assert entry is None or entry.stats is None
        unreadable = extras.get("inference.calendar_features")
        assert unreadable is None or unreadable.stats is None
        issued = extras.get("inference.day_ahead_forecasts")
        assert issued is None or issued.stats is None
        assert history.read_bytes() == b'[{"event":"before_pipeline_run"}]'
