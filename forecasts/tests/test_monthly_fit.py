"""The quarterly coverage audit is durable even when the fit cannot start."""
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, cast
import unittest
from unittest.mock import patch
from uuid import uuid4

import polars as pl
import pyarrow as pa

from coppersushi.pipelines.market_data.data_sources.editions import publish_edition
from coppersushi.pipelines.market_data.data_sources.responses import save_response
from coppersushi.pipelines.market_data.edition_models import PriceRow
from coppersushi.pipelines.market_data.response_models import Poll
from coppersushi.pipelines.market_data.test_editions import ArchiveS3, DAY, price, publish
from forecasts import daily, monthly_fit
from forecasts.config import RunConfig
from forecasts.inputs.fresh_sources import required_lag_dates
from forecasts.inputs.schemas import SCHEMAS
from forecasts.inputs.tests.test_snapshot import write_snapshot
from forecasts.market import cutoff, quarters
from forecasts.monthly_fit import fit_bundle
from forecasts.evaluation.tests.test_evaluation import config as evaluation_config, history

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class MonthlyCoverageTests(unittest.TestCase):
    def test_training_failure_never_publishes_a_bundle(self) -> None:
        config = evaluation_config()
        fit_day = config.evaluation_start
        records = history(config.history_start, fit_day)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshot, bundle = root / "complete", root / "bundle"
            snapshot.mkdir()
            write_snapshot(snapshot, records)
            with patch("forecasts.training.fit.CatBoostRegressor.fit", side_effect=ValueError("failed training")):
                with self.assertRaisesRegex(ValueError, f"prices CatBoost fit failed for {fit_day}"):
                    fit_bundle(fit_day, snapshot, config, bundle)
            self.assertFalse(bundle.exists())

            records["prices"].pop()
            incomplete = root / "incomplete"
            incomplete.mkdir()
            write_snapshot(incomplete, records)
            with self.assertRaisesRegex(ValueError, "Eligible SMARD training labels.*1 missing quarter"):
                fit_bundle(fit_day, incomplete, config, bundle)
            self.assertFalse(bundle.exists())

    def test_monthly_and_daily_commands_round_trip_a_native_model(self) -> None:
        config = evaluation_config()
        fit_day = config.evaluation_start
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshot = root / "snapshot"
            snapshot.mkdir()
            records = history(config.history_start, fit_day)
            write_snapshot(snapshot, records)
            settings = root / "config.json"
            settings.write_text(json.dumps(config.to_dict()))
            bundle, output = root / "bundle", root / "edition.json"
            with patch("sys.argv", ["monthly_fit", "--fit-day", fit_day.isoformat(), "--snapshot", str(snapshot),
                                    "--config", str(settings), "--output", str(bundle)]):
                monthly_fit.main()
            with patch("sys.argv", ["daily", "--delivery-date", fit_day.isoformat(), "--snapshot", str(snapshot),
                                    "--run", str(bundle), "--replay", "--output", str(output)]):
                daily.main()
            edition = daily.validate_reconstructed_edition(output.read_bytes(), delivery_date=fit_day)
            fit = daily.RunManifest.model_validate_json((bundle / "manifest.json").read_bytes())
            expected_training_rows = sum(1 for _ in quarters(config.train_start, fit_day))
            self.assertEqual(fit.training_rows, expected_training_rows)
            self.assertEqual(fit.expected_training_rows, expected_training_rows)
            self.assertEqual(edition.run_id, fit.run_id)
            self.assertEqual([row.delivery_utc for row in edition.quarters],
                             list(quarters(fit_day, fit_day + timedelta(days=1))))

            store = ArchiveS3()
            client = cast("S3Client", store)
            observations = {row["valid_utc"]: Decimal(str(row["price_eur_mwh"])) for row in records["prices"]}
            issue_time = cutoff(fit_day) - timedelta(minutes=1)
            for lag_day in required_lag_dates(fit_day):
                store.now = cutoff(lag_day) + timedelta(hours=2)
                poll = Poll(publisher="smard", zone="DE-LU", attempt_id=uuid4(), delivery_day=lag_day,
                            dataset="day_ahead_auction_prices")
                receipt = save_response(client, "fixture", poll, b"synthetic response",
                                        received_at=store.now, http_status=200)
                rows = [PriceRow(interval=quarter, zone="DE-LU", price=observations[quarter])
                        for quarter in quarters(lag_day, lag_day + timedelta(days=1))]
                publish_edition(client, "fixture", receipt, rows)

            live_output = root / "live.json"
            with (
                patch("forecasts.inputs.market_archive.boto3.client", return_value=store),
                patch("forecasts.daily.datetime", wraps=datetime) as clock,
                patch("forecasts.daily._published_before", return_value=True),
                patch("sys.argv", ["daily", "--delivery-date", fit_day.isoformat(), "--archive-bucket", "fixture",
                                   "--run", str(bundle), "--output", str(live_output)]),
            ):
                clock.now.return_value = issue_time
                daily.main()
            live = daily.validate_issued_edition(live_output.read_bytes(), delivery_date=fit_day)
            self.assertEqual(live.run_id, fit.run_id)
            self.assertEqual(live.input_cutoff, issue_time)
            self.assertEqual(live.quarters, edition.quarters)

    def test_failed_audit_keeps_all_selections_without_publishing(self) -> None:
        config = RunConfig.from_dict(json.loads((Path(__file__).parents[1] / "run-config.json").read_bytes()))
        fit_day = date(2026, 11, 1)
        prices = pa.table({"prices": []})
        audit = pl.DataFrame({"valid_utc": ["a", "b", "c"], "source": ["snapshot", "missing", "error"],
                              "reason": [None, "absent", "conflicting editions"]})
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            coverage = root / "audit"
            with patch("forecasts.monthly_fit.read_local", return_value=(
                {"snapshot_id": str(config.snapshot_id)}, {"prices": prices}
            )), patch("forecasts.monthly_fit.boto3.client"), patch(
                "forecasts.monthly_fit.TrainingEditions"
            ) as editions, patch("forecasts.monthly_fit.run_training") as train:
                editions.return_value.audit.return_value = audit
                with self.assertRaisesRegex(ValueError, "2 ineligible selections"):
                    fit_bundle(fit_day, root / "snapshot", config, root / "model",
                               archive_bucket="market", coverage_output=coverage)
                train.assert_not_called()
            self.assertFalse((root / "model").exists())
            self.assertTrue(pl.read_parquet(coverage / "selections.parquet").equals(audit))
            summary = json.loads((coverage / "coverage.json").read_bytes())
            self.assertEqual(summary["status"], "failed")
            self.assertEqual(summary["fit_cutoff_utc"], "2026-10-31T10:00:00+00:00")
            self.assertEqual(summary["source_counts"], {"snapshot": 1, "missing": 1, "error": 1})

    def test_missing_receipt_metadata_reaches_quarterly_report(self) -> None:
        config = RunConfig.from_dict(json.loads((Path(__file__).parents[1] / "run-config.json").read_bytes()))
        config = replace(config, history_start=DAY - timedelta(days=14), train_start=DAY,
                         evaluation_start=date(2026, 12, 1), end_exclusive=date(2027, 1, 1))
        store = ArchiveS3()
        receipt = publish(store, "smard", "DE-LU", [price()])
        key = f"market-data/attempts/{receipt.attempt_id}"
        store.metadata[key].clear()
        prices = pa.Table.from_pylist([], schema=SCHEMAS["prices"])
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            coverage = root / "audit"
            with patch("forecasts.monthly_fit.read_local", return_value=(
                {"snapshot_id": str(config.snapshot_id)}, {"prices": prices}
            )), patch("forecasts.monthly_fit.boto3.client", return_value=store), patch(
                "forecasts.monthly_fit.datetime", wraps=datetime
            ) as clock:
                clock.now.return_value = datetime(2026, 12, 1, tzinfo=UTC)
                with self.assertRaisesRegex(ValueError, "ineligible selections"):
                    fit_bundle(date(2026, 12, 1), root / "snapshot", config, root / "model",
                               archive_bucket="market", coverage_output=coverage)
            self.assertFalse((root / "model").exists())
            audit = pl.read_parquet(coverage / "selections.parquet")
            failed = audit.filter((pl.col("source") == "error") & (pl.col("purpose") == "label"))
            self.assertEqual(failed.height, 96)
            for row in failed.iter_rows(named=True):
                self.assertIn(f"Missing receipt metadata at {key}", row["reason"])
                self.assertIn(DAY.isoformat(), row["reason"])
                self.assertIn(row["cutoff"].isoformat(), row["reason"])

    def test_overlapping_outputs_are_rejected_before_reading_sources(self) -> None:
        config = RunConfig.from_dict(json.loads((Path(__file__).parents[1] / "run-config.json").read_bytes()))
        with TemporaryDirectory() as temporary:
            bundle = Path(temporary) / "bundle"
            for coverage in (bundle, bundle / "audit", bundle.parent):
                with self.subTest(coverage=coverage), self.assertRaisesRegex(ValueError, "cannot contain"):
                    fit_bundle(date(2026, 11, 1), bundle / "snapshot", config, bundle,
                               archive_bucket="market", coverage_output=coverage)
            self.assertFalse(bundle.exists())
