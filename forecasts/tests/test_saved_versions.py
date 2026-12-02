"""Verify the standalone evaluator across a model change in a retained backtest."""
from dataclasses import replace
from datetime import date
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import polars as pl
from polars.testing import assert_frame_equal

from forecasts.config import RunConfig
from forecasts.evaluation.workflow import evaluate_model_versions
from forecasts.run_directory import bind_saved_model_evaluation
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local


class EvaluationOutputTests(unittest.TestCase):
    def test_source_bundle_cannot_be_used_as_evaluation_output(self) -> None:
        config_path = Path(__file__).resolve().parents[1] / "run-config.json"
        config = RunConfig.from_dict(json.loads(config_path.read_bytes()))
        with TemporaryDirectory() as source:
            directory = Path(source)
            with self.assertRaisesRegex(ValueError, "separate output directory"):
                bind_saved_model_evaluation(directory, directory / "models", config)
            self.assertEqual(list(directory.iterdir()), [])


@unittest.skipUnless(os.environ.get("FORECAST_SAVED_BACKTEST") and os.environ.get("FORECAST_BASELINE_SNAPSHOT"),
                     "Set FORECAST_SAVED_BACKTEST and FORECAST_BASELINE_SNAPSHOT to the retained baseline artifacts")
class SavedVersionEvaluationTests(unittest.TestCase):
    def test_midmonth_evaluation_matches_saved_predictions_across_refit(self) -> None:
        source = Path(os.environ["FORECAST_SAVED_BACKTEST"])
        manifest, tables = read_local(Path(os.environ["FORECAST_BASELINE_SNAPSHOT"]))
        config = RunConfig.from_dict(json.loads((source / "config.json").read_bytes()))
        self.assertEqual(config.snapshot_id, manifest["snapshot_id"])
        requested = replace(config, evaluation_start=date(2026, 3, 29), end_exclusive=date(2026, 4, 2))
        baseline = pl.read_parquet(source / "predictions.parquet").filter(
            (pl.col("delivery_date") >= requested.evaluation_start) & (pl.col("delivery_date") < requested.end_exclusive))
        with TemporaryDirectory() as output:
            report = evaluate_model_versions(InputReader(tables), requested, Path(output), restore_models=source / "models")
            assert_frame_equal(pl.read_parquet(Path(output) / "predictions.parquet"), baseline, check_exact=True)
            self.assertFalse((Path(output) / "models").exists())
            self.assertEqual(report["delivery_rows"], 380)
            self.assertEqual([fold["first_delivery_day"] for fold in report["folds"]], ["2026-03-01", "2026-04-01"])
            self.assertEqual(report["folds"][0]["evaluation_start"], "2026-03-29")
