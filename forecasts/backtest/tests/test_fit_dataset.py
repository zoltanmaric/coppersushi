"""Fit provenance must survive restoration and reject partial or mismatched bundles."""
from dataclasses import replace
import fcntl
import os
from datetime import date
import json
from pathlib import Path

from catboost import CatBoostRegressor
from kedro.io import DatasetError
import polars as pl
import pytest

from forecasts.catalog import forecast_catalog
from forecasts.config import RunConfig, SnapshotId
from forecasts.date_range import DateRange
from forecasts.backtest.fit_dataset import FitBatch, FitBundleDataset, FitComponentDataset, ModelFit
from forecasts.backtest.training import train_model_versions
from forecasts.backtest.windows import BacktestWindow, build_backtest_windows
from forecasts.evaluation.pipeline import ScheduledModelVersionsDataset, select_scheduled_model_versions
from forecasts.training.fit_records import FitBundle
from forecasts.model.contracts import Reference
from forecasts.model.window import TrainingWindow
from forecasts.provenance import digest


def settings_for_april() -> RunConfig:
    path = Path(__file__).resolve().parents[2] / "run-config.json"
    baseline = RunConfig.from_dict(json.loads(path.read_bytes()))
    return replace(baseline, evaluation_start=date(2026, 4, 1), end_exclusive=date(2026, 5, 1))


def test_backtest_period_allows_a_gap_but_rejects_training_overlap() -> None:
    training = TrainingWindow(start=date(2026, 1, 1), end_exclusive=date(2026, 4, 1))
    period = DateRange(start=date(2026, 4, 15), end_exclusive=date(2026, 4, 16))
    assert list(BacktestWindow(training_window=training, forecast_period=period).forecast_period.days()) == [period.start]
    with pytest.raises(ValueError, match="overlaps"):
        BacktestWindow(training_window=training, forecast_period=DateRange(start=date(2026, 3, 31), end_exclusive=period.end_exclusive))
    with pytest.raises(ValueError, match="at least one day"):
        DateRange(start=period.start, end_exclusive=period.start)


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    settings = settings_for_april()
    plans = build_backtest_windows(settings)
    window, = plans
    price_model = CatBoostRegressor(iterations=1, depth=1, verbose=False, allow_writing_files=False, thread_count=1)
    price_model.fit([[1], [2], [3]], [1, 2, 3])
    reference = Reference(medians={0: 1.0}, offsets=[0.0] * 5, calibration_rows=3, excluded_rows=0)
    (tmp_path / "config.json").write_text(json.dumps(settings.to_dict()))
    pl.DataFrame({"price": [1.0]}).write_parquet(tmp_path / "features.parquet")
    FitBundleDataset(tmp_path).save(FitBatch(settings, plans, {window: ModelFit({"prices": price_model}, 3)},
                                             {window: reference}, "a" * 64, digest(tmp_path / "features.parquet")))
    return tmp_path


@pytest.mark.parametrize(("field", "value", "message"), [
    ("files_sha256", {}, "incomplete artifact manifest"),
    ("snapshot_id", "0" * 64, "different training configuration or snapshot"),
    ("train_start", "2026-03-16", "training window or cutoff"),
    ("fit_cutoff", "2026-04-04T11:00:00Z", "training window or cutoff"),
    ("end_exclusive", "2026-05-04", "training window or cutoff"),
])
def test_fit_rejects_tampered_manifest(saved: Path, field: str, value: object, message: str) -> None:
    path = saved / "fit_diagnostics.json"
    records = json.loads(path.read_bytes())
    records[0][field] = value
    path.write_text(json.dumps(records))
    with pytest.raises(DatasetError, match=message):
        FitBundleDataset(saved).load()


def test_restore_requires_matching_training_settings_and_effective_fit(saved: Path) -> None:
    bundle = FitBundleDataset(saved).load()
    assert bundle is not None
    assert all(fit.record.features_sha256 == digest(saved / "features.parquet") for fit in bundle.fits.values())
    settings = settings_for_april()
    select_scheduled_model_versions(bundle, replace(settings, evaluation_start=date(2026, 4, 10)))
    for wrong in [replace(settings, snapshot_id=SnapshotId("0" * 64)),
                  replace(settings, catboost=replace(settings.catboost, depth=1))]:
        with pytest.raises(ValueError, match="training configuration or snapshot"):
            select_scheduled_model_versions(bundle, wrong)
    with pytest.raises(ValueError, match="No preserved scheduled fit"):
        select_scheduled_model_versions(bundle, replace(settings, end_exclusive=date(2026, 5, 2)))


def test_training_only_requires_training_inputs() -> None:
    pipeline = train_model_versions()
    assert pipeline.inputs() == {"verified_price_snapshot", "forecast_run_config", "backtest.day_ahead_features", "params:backtest_output"}


def test_legacy_restore_requires_independent_tracked_file_hashes(saved: Path) -> None:
    dataset = FitBundleDataset(saved)
    assert dataset.exists()
    fresh = dataset.load()
    (saved / "fit_diagnostics.json").unlink()
    records = [fit.record.scoring_record() for fit in fresh.fits.values()]
    (saved / "report.json").write_text(json.dumps({"folds": records}))
    assert not dataset.exists()
    with pytest.raises(DatasetError, match="no tracked manifest"):
        dataset.load()
    reference = saved / "models/2026-04-01/reference.json"
    reference.write_text(json.dumps(json.loads(reference.read_text()), indent=2))
    (reference.parent / "failures.json").write_text("{}\n")
    artifacts = {str(f.relative_to(saved)): digest(f) for f in saved.rglob("*") if f.is_file()}
    manifest = {"config": settings_for_april().to_dict(), "artifacts": artifacts}
    (saved / "manifest.json").write_text(json.dumps(manifest))
    assert dataset.exists()
    restored = dataset.load()
    assert restored.fits.keys() == fresh.fits.keys()
    for day, fit in restored.fits.items():
        assert fit.reference == fresh.fits[day].reference
        assert fit.record.model_version_id == FitBundleDataset(saved).load().fits[day].record.model_version_id
    (saved / "models/2026-04-01/prices.cbm").write_bytes(b"wrong fold")
    with pytest.raises(DatasetError, match="checksum mismatch"):
        dataset.load()


def test_publisher_pins_verified_bytes_before_another_run_replaces_them(saved: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = settings_for_april()
    windows = build_backtest_windows(config)
    window, = windows
    day = window.end_exclusive
    original = FitBundleDataset(saved).load().fits[day]
    models = {window: ModelFit(original.models, original.record.training_rows)}
    references = {window: original.reference}
    other_history = window.model_copy(update={"start": date(2026, 3, 16)})
    assert other_history != window
    assert references[window.model_copy()] == original.reference
    with pytest.raises(ValueError, match="configured backtest windows"):
        FitBundleDataset(saved).publish(FitBatch(config, windows, models, {other_history: original.reference}, "a" * 64, digest(saved / "features.parquet")))
    publisher = FitBundleDataset(saved)
    verify = publisher._load_verified

    def verify_while_other_readers_are_excluded() -> FitBundle:
        fd = os.open(saved, os.O_RDONLY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        return verify()

    monkeypatch.setattr(publisher, "_load_verified", verify_while_other_readers_are_excluded)
    first = publisher.publish(FitBatch(config, windows, models, references, "a" * 64, digest(saved / "features.parquet")))
    changed: Reference = {**original.reference, "offsets": [1.0] * len(config.quantiles)}
    second = FitBundleDataset(saved).publish(FitBatch(config, windows, models, {window: changed}, "a" * 64, digest(saved / "features.parquet")))
    handoff = FitComponentDataset(saved, "published_model_versions")
    handoff.save(first)
    assert json.loads(handoff.preview())[0]["model_version_id"] == first.fits[day].record.model_version_id
    handoff.release()
    assert json.loads(handoff.preview())[0]["model_version_id"] == second.fits[day].record.model_version_id
    assert first.fits[day].reference == original.reference
    assert second.fits[day].reference == changed
    assert first.fits[day].record.model_version_id != second.fits[day].record.model_version_id
    assert FitBundleDataset(saved).load().fits[day].record.model_version_id == second.fits[day].record.model_version_id


def test_catalog_previews_show_published_fit_components_after_release(saved: Path) -> None:
    catalog = forecast_catalog({"backtest_output": str(saved), "restore_models": str(saved / "models")})
    day = "2026-04-01"
    bundle_start = FitBundleDataset(saved).load().config.evaluation_start.isoformat()
    record, = json.loads((saved / "fit_diagnostics.json").read_bytes())
    for name in ("train_model_versions.backtest_windows", "train_model_versions.price_models", "train_model_versions.seasonal_references"):
        dataset = catalog[name]
        assert isinstance(dataset, FitComponentDataset)
        marker = object()
        dataset.save(marker)
        assert dataset.load() is marker
        dataset.release()
        preview = json.loads(dataset.preview())[day]
        if name.endswith(".backtest_windows"):
            assert preview["train_start"] == record["train_start"]
            assert preview["train_end_exclusive"] == day
            assert preview["forecast_start"] == max(day, bundle_start)
            assert preview["forecast_end_exclusive"] == record["end_exclusive"]
        elif name.endswith(".price_models"):
            assert preview["models_sha256"]["prices.cbm"] == record["files_sha256"]["prices.cbm"]
        else:
            assert preview == record["reference"]
    source = catalog["stored_model_versions"]
    assert isinstance(source, FitBundleDataset)
    model_version_id = FitBundleDataset(saved).load().fits[date.fromisoformat(day)].record.model_version_id
    assert json.loads(source.preview()) == [{"model_version_id": model_version_id, **record}]


def test_scheduled_preview_restores_only_evaluated_versions_and_serving_dates(saved: Path) -> None:
    bundle = FitBundleDataset(saved).load()
    settings = replace(bundle.config, evaluation_start=date(2026, 4, 10), end_exclusive=date(2026, 4, 15))
    selected = select_scheduled_model_versions(bundle, settings)
    output = saved / "short-evaluation"
    output.mkdir()
    paths = {"backtest_output": str(output), "restore_models": str(saved / "models")}
    handoff = forecast_catalog(paths)["scheduled_model_versions"]
    handoff.save(selected)
    assert handoff.load() is selected
    handoff.release()
    handoff = forecast_catalog(paths)["scheduled_model_versions"]
    assert isinstance(handoff, ScheduledModelVersionsDataset)
    preview = json.loads(handoff.preview())
    day, fit = next(iter(selected.fits.items()))
    assert preview == {day.isoformat(): {"model_version_id": fit.record.model_version_id,
                                        "forecast_start": "2026-04-10", "forecast_end_exclusive": "2026-04-15",
                                        "files_sha256": fit.record.files_sha256}}
