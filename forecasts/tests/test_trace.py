"""Follow a real forecast across a refit while the scoring truth changes."""
from dataclasses import replace
from datetime import date, datetime, timedelta, UTC
import json
from pathlib import Path
from unittest.mock import patch

from kedro.io import DatasetError, MemoryDataset
from kedro.runner import SequentialRunner
import polars as pl
import pytest

from forecasts.catalog import forecast_catalog
from forecasts.config import SnapshotId
from forecasts.inference.contracts import Predictions
from forecasts.evaluation.contracts import ForecastsWithActuals
from forecasts.backtest.fit_dataset import FitBundleDataset
from forecasts.evaluation.score_pipeline import score_forecasts, join_price_actuals
from forecasts.provenance import digest
from forecasts.tests.test_evaluation import config, history, reader
from forecasts.evaluation.trace import read_forecast_trace, inspect_delivery_interval
from forecasts.evaluation.workflow import evaluate
from forecasts.inputs.tests.test_snapshot import write_snapshot
from forecasts.market import cutoff


def test_trace_distinguishes_eligible_training_label_from_final_truth(tmp_path: Path) -> None:
    settings = replace(config(), evaluation_start=date(2026, 4, 30), end_exclusive=date(2026, 5, 2))
    records = history(settings.history_start, settings.end_exclusive)
    delivery = datetime(2026, 4, 29, 22, tzinfo=UTC)
    original, = [r for r in records["prices"] if r["valid_utc"] == delivery]
    late = dict(original, version_id="corrected-after-refit", price_eur_mwh=10001.,
                source_update_utc=cutoff(date(2026, 5, 1)) + timedelta(hours=1))
    records["prices"].append(late)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    with patch("forecasts.inputs.tests.test_snapshot.history", return_value=records):
        manifest = write_snapshot(snapshot)
    settings = replace(settings, snapshot_id=SnapshotId(manifest["snapshot_id"]))
    output = tmp_path / "backtest"
    evaluate(reader(records), settings, output)

    trace = read_forecast_trace(output, snapshot, delivery)
    # The original declaration settings may no longer be present after collection.
    catalog = forecast_catalog({"config_path": str(tmp_path / "removed-settings.json"),
                                "backtest_output": str(output), "snapshot_path": str(snapshot)})
    catalog["params:delivery_utc"] = MemoryDataset(data=delivery)
    SequentialRunner().run(inspect_delivery_interval(), catalog)
    assert catalog.load("forecast_trace") == trace.model_dump(mode="json")
    assert trace.training_window.end_exclusive == date(2026, 4, 1)
    assert trace.evaluation_price_actual.version_id == late["version_id"]
    assert trace.later_training_price_actual is not None
    assert trace.later_training_price_actual.first_training_window_end == date(2026, 5, 1)
    assert trace.later_training_price_actual.revision.version_id == original["version_id"]
    lag, = [r for r in trace.lag_revisions if r.lag_days == 1]
    assert lag.price_eur_mwh == trace.model_inputs["price_lag_1"]
    assert lag.valid_utc == delivery - timedelta(days=1)

    # Keep upstream evidence intact and replace one record at each persisted handoff.
    changes = [
        ("forecast_quarters.parquet", "delivery_utc", "price_lag_1", -991., "Inference inputs"),
        ("selected_price_revisions.parquet", "valid_utc", "version_id", "unseen", "Selected price revisions"),
        ("lag_revisions.parquet", "delivery_utc", "version_id", "unseen", "Saved lag revisions"),
        ("fit_labels/2026-05-01.parquet", "valid_utc", "version_id", "unseen", "Saved label"),
        ("training_rows/2026-05-01.parquet", "delivery_utc", "target", -991., "Training example"),
    ]
    for filename, key, column, replacement, reason in changes:
        path = output / filename
        saved = path.read_bytes()
        source_time = lag.valid_utc if filename == "selected_price_revisions.parquet" else delivery
        changed = pl.read_parquet(path).with_columns(
            pl.when(pl.col(key) == source_time).then(pl.lit(replacement)).otherwise(pl.col(column)).alias(column))
        changed.write_parquet(path)
        with pytest.raises(ValueError, match=reason):
            read_forecast_trace(output, snapshot, delivery)
        path.write_bytes(saved)

    # Replace the native model and its published fingerprint together, leaving both saved forecasts intact.
    model = output / trace.model_file
    model.write_bytes((output / "models/2026-05-01/prices.cbm").read_bytes())
    diagnostics = output / "fit_diagnostics.json"
    fits = json.loads(diagnostics.read_bytes())
    assert digest(model) != fits[0]["files_sha256"][model.name]
    fits[0]["files_sha256"][model.name] = digest(model)
    diagnostics.write_text(json.dumps(fits))
    replacement = FitBundleDataset(output).load()
    assert replacement.fits[date(2026, 4, 1)].record.model_version_id != trace.model_version_id
    with pytest.raises(ValueError, match="Issued fit identity"):
        read_forecast_trace(output, snapshot, delivery)
    issued = Predictions.validate(pl.read_parquet(output / "evaluation_predictions.parquet"))
    with pytest.raises(ValueError, match="Issued fit identity"):
        join_price_actuals(issued, reader(records).price_snapshot, settings, replacement)
    scored = ForecastsWithActuals.validate(pl.read_parquet(output / "predictions.parquet"))
    with pytest.raises(ValueError, match="Issued fit identity"):
        score_forecasts(scored, replacement, settings)

    model.write_bytes(b"replaced model")
    with pytest.raises((DatasetError, ValueError), match="checksum mismatch"):
        read_forecast_trace(output, snapshot, delivery)
