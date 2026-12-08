"""Verify the standalone evaluator across a model change in a retained backtest."""
from dataclasses import replace
from datetime import date
import json
import os
import subprocess
import sys
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest

import polars as pl
import pyarrow.parquet as pq
from kedro.io import DatasetError
from polars.testing import assert_frame_equal

from forecasts.catalog import forecast_catalog
from forecasts.config import RunConfig
from forecasts.evaluation.pipeline import ScheduledModelVersionsDataset
from forecasts.evaluation.workflow import evaluate_model_versions
from forecasts.inputs.prices import read_prices
from forecasts.inputs.snapshot import canonical, identity, read_local
from forecasts.model.features import build_day_ahead_price_features, build_feature_requests
from forecasts.provenance import digest
from forecasts.run_directory import bind_run_config, bind_saved_model_evaluation


class EvaluationOutputTests(unittest.TestCase):
    def test_source_bundle_cannot_be_used_as_evaluation_output(self) -> None:
        config_path = Path(__file__).resolve().parents[1] / "run-config.json"
        config = RunConfig.from_dict(json.loads(config_path.read_bytes()))
        with TemporaryDirectory() as source:
            directory = Path(source)
            with self.assertRaisesRegex(ValueError, "separate output directory"):
                bind_saved_model_evaluation(directory, directory / "models", config)
            self.assertEqual(list(directory.iterdir()), [])

    def test_replay_claims_one_source_and_preserves_a_different_producer(self) -> None:
        config_path = Path(__file__).resolve().parents[1] / "run-config.json"
        config = RunConfig.from_dict(json.loads(config_path.read_bytes()))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b, replay = root / "a", root / "b", root / "replay"
            for run in (a, b):
                (run / "models").mkdir(parents=True)
                (run / "fit_diagnostics.json").write_text(json.dumps({"model": run.name}))
                (run / "predictions.parquet").write_bytes(run.name.encode())
                (run / "config.json").write_bytes(canonical(config.to_dict()))
            with self.assertRaisesRegex(ValueError, "producing backtest"):
                evaluate_model_versions(root / "snapshot", config, b, restore_models=a / "models")
            self.assertEqual((b / "predictions.parquet").read_bytes(), b"b")
            self.assertFalse((b / "evaluation_source.json").exists())
            bind_saved_model_evaluation(replay, a / "models", config)
            (replay / "predictions.parquet").write_bytes(b"first replay")
            bind_saved_model_evaluation(replay, a / "models", config)
            with self.assertRaisesRegex(ValueError, "Different model source"):
                evaluate_model_versions(root / "snapshot", config, replay, restore_models=b / "models")
            with self.assertRaisesRegex(ValueError, "saved-model evaluation"):
                bind_run_config(replay, config)
            self.assertEqual((replay / "predictions.parquet").read_bytes(), b"first replay")
            (replay / "evaluation_source.json").unlink()
            with self.assertRaisesRegex(ValueError, "Cannot establish the source"):
                bind_saved_model_evaluation(replay, a / "models", config)

    def test_completed_tracked_run_rejects_another_run_with_identical_settings(self) -> None:
        config_path = Path(__file__).resolve().parents[1] / "run-config.json"
        config = RunConfig.from_dict(json.loads(config_path.read_bytes()))
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "config.json").write_bytes(canonical(config.to_dict()))
            tracked = run / "manifest.json"
            tracked.write_text(json.dumps({"run_id": "original"}))
            bind_run_config(run, config)
            contents = canonical({"run_id": "original", "artifacts": {"report.json": "a" * 64}})
            tracked.write_bytes(contents)
            with self.assertRaisesRegex(ValueError, "Completed tracked run"):
                bind_run_config(run, config)
            self.assertEqual(tracked.read_bytes(), contents)


@unittest.skipUnless(os.environ.get("FORECAST_SAVED_BACKTEST") and os.environ.get("FORECAST_BASELINE_SNAPSHOT"),
                     "Set FORECAST_SAVED_BACKTEST and FORECAST_BASELINE_SNAPSHOT to the retained baseline artifacts")
class SavedVersionEvaluationTests(unittest.TestCase):
    def test_midmonth_evaluation_matches_saved_predictions_across_refit(self) -> None:
        source = Path(os.environ["FORECAST_SAVED_BACKTEST"])
        snapshot = Path(os.environ["FORECAST_BASELINE_SNAPSHOT"])
        config = RunConfig.from_dict(json.loads((source / "config.json").read_bytes()))
        requested = replace(config, evaluation_start=date(2026, 3, 29), end_exclusive=date(2026, 4, 2))
        baseline = pl.read_parquet(source / "predictions.parquet").filter(
            (pl.col("delivery_date") >= requested.evaluation_start) & (pl.col("delivery_date") < requested.end_exclusive))
        with TemporaryDirectory() as output:
            report = evaluate_model_versions(snapshot, requested, Path(output), restore_models=source / "models")
            assert_frame_equal(pl.read_parquet(Path(output) / "predictions.parquet"), baseline, check_exact=True)
            self.assertFalse((Path(output) / "models").exists())
            self.assertEqual(report["delivery_rows"], 380)
            self.assertEqual([fold["first_delivery_day"] for fold in report["folds"]], ["2026-03-01", "2026-04-01"])
            self.assertEqual(report["folds"][0]["evaluation_start"], "2026-03-29")
            catalog = forecast_catalog({"backtest_output": output, "restore_models": str(source / "models")})
            handoff = catalog["scheduled_model_versions"]
            assert isinstance(handoff, ScheduledModelVersionsDataset)
            preview = json.loads(handoff.preview())
            self.assertEqual(list(preview), ["2026-03-01", "2026-04-01"])
            for fold, start, end in (("2026-03-01", "2026-03-29", "2026-04-01"),
                                     ("2026-04-01", "2026-04-01", "2026-04-02")):
                version, = baseline.filter(pl.col("fold") == date.fromisoformat(fold))["model_version_id"].unique()
                self.assertEqual((preview[fold]["model_version_id"], preview[fold]["forecast_start"],
                                  preview[fold]["forecast_end_exclusive"]), (version, start, end))
            (Path(output) / "scheduled_model_versions.json").unlink()
            earlier_preview = json.loads(handoff.preview())
            self.assertEqual(earlier_preview, {day: {k: v for k, v in details.items() if k != "files_sha256"}
                                               for day, details in preview.items()})

    def test_swapped_snapshot_and_features_fail_before_forecasting(self) -> None:
        source = Path(os.environ["FORECAST_SAVED_BACKTEST"])
        snapshot = Path(os.environ["FORECAST_BASELINE_SNAPSHOT"])
        config = RunConfig.from_dict(json.loads((source / "config.json").read_bytes()))
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            other = work / "other-snapshot"
            other.mkdir()
            # Same physical prices grid, an independently content-addressed set of revisions.
            manifest = json.loads((snapshot / "manifest.json").read_bytes())
            shifted = pl.read_parquet(snapshot / "prices.parquet").with_columns(pl.col("price_eur_mwh") + 10)
            pq.write_table(shifted.to_arrow().cast(pq.read_schema(snapshot / "prices.parquet")), other / "prices.parquet")
            price_file = manifest["files"]["prices"]
            price_file.update(sha256=digest(other / "prices.parquet"), bytes=(other / "prices.parquet").stat().st_size)
            del manifest["snapshot_id"]
            for name, entry in manifest["files"].items():
                del entry["key"]
                if name != "prices":
                    (other / entry["file"]).symlink_to(snapshot / entry["file"])
            snapshot_id = identity(manifest)
            for name, entry in manifest["files"].items():
                entry["key"] = f"snapshots/{snapshot_id}/{name}.parquet"
            manifest["snapshot_id"] = snapshot_id
            (other / "manifest.json").write_bytes(canonical(manifest))
            other_manifest, tables = read_local(other)
            self.assertNotEqual(other_manifest["snapshot_id"], config.snapshot_id)

            with self.assertRaisesRegex(DatasetError, "configured input snapshot"):
                evaluate_model_versions(other, config, work / "wrong-truth", restore_models=source / "models")

            run = work / "source"
            run.mkdir()
            (run / "models").mkdir()
            for day in (source / "models").iterdir():
                (run / "models" / day.name).symlink_to(day, target_is_directory=True)
            copyfile(source / "config.json", run / "config.json")
            copyfile(source / "fit_diagnostics.json", run / "fit_diagnostics.json")
            requests = build_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
            swapped = build_day_ahead_price_features(read_prices(tables["prices"]), requests)
            original = pl.read_parquet(source / "features.parquet")
            self.assertEqual(swapped.schema, original.schema)
            self.assertTrue(swapped["delivery_utc"].equals(original["delivery_utc"]))
            self.assertFalse(swapped["price_lag_1"].equals(original["price_lag_1"]))
            swapped.write_parquet(run / "features.parquet")
            with self.assertRaisesRegex(DatasetError, "differs from snapshot.*at"):
                evaluate_model_versions(snapshot, config, work / "unsealed", restore_models=run / "models")

            records = json.loads((run / "fit_diagnostics.json").read_bytes())
            for record in records:
                record["features_sha256"] = digest(source / "features.parquet")
            (run / "fit_diagnostics.json").write_bytes(canonical(records))
            with self.assertRaisesRegex(DatasetError, "checksum differs"):
                evaluate_model_versions(snapshot, config, work / "sealed", restore_models=run / "models")
            result = subprocess.run(
                [sys.executable, "-m", "kedro", "run", "--pipelines", "evaluate_model_versions"],
                cwd=Path(__file__).resolve().parents[1], text=True, capture_output=True,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2]), "KEDRO_DISABLE_TELEMETRY": "1",
                     "FORECAST_RESTORE_MODELS": str(run / "models"), "FORECAST_SNAPSHOT": str(snapshot),
                     "FORECAST_BACKTEST_OUTPUT": str(work / "cli"), "FORECAST_RUN_CONFIG": str(run / "config.json")},
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("checksum differs", result.stdout + result.stderr)
            for output in ("wrong-truth", "unsealed", "sealed", "cli"):
                self.assertFalse((work / output / "predictions.parquet").exists())
