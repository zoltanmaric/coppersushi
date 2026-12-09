"""Archived-source coverage and outcome joins using synthetic input files."""
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import pyarrow as pa

from forecasts.inputs.prices import PriceHistory
from forecasts.inputs.schemas import SCHEMAS
from forecasts.inputs.sources import SourceArchive, COUNTRY, load_weather, stamp
from forecasts.market import cutoff
from forecasts.source_audit.dataset import build_rows, replay_snapshot

FIXTURES = Path(__file__).parent / "fixtures"


class SourceAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.prices = {stamp(t): p for t, p in json.loads((FIXTURES / "prices.json").read_text()).items()}

    def test_snapshot_audit_requires_weather_and_demand_tables(self) -> None:
        prices = pa.Table.from_pylist([], schema=SCHEMAS["prices"])
        with self.assertRaisesRegex(ValueError, "full historical snapshot; missing demand, weather tables"):
            replay_snapshot({"prices": prices}, date(2026, 3, 29), date(2026, 3, 30))

    def test_weather_shift_repeat_gaps_and_ending_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weather.zip"
            with ZipFile(path, "w") as archive:
                archive.write(FIXTURES / "history.json", "history.json")
            weather, metadata = load_weather(SourceArchive.read(path), [("Hamburg", 53.55, 9.99)])
        rows = build_rows(PriceHistory.from_series(self.prices), weather, {}, date(2026, 3, 29), date(2026, 3, 30))
        first_hour = [r for r in rows if r["delivery_utc"].startswith("2026-03-29T00:")]
        self.assertEqual(len(first_hour), 4)
        self.assertTrue(all(r["shortwave_radiation_hamburg"] == 100 for r in first_hour))
        self.assertTrue(all(r["temperature_2m_hamburg"] == 8 for r in first_hour))
        next_hour = next(r for r in rows if r["delivery_utc"] == "2026-03-29T01:00:00+00:00")
        self.assertEqual(next_hour["shortwave_radiation_hamburg"], 200)
        self.assertEqual(next_hour["wind_speed_120m_hamburg_missing"], 1)
        self.assertEqual(next_hour["weather_source_unavailable"], 0)
        self.assertEqual(metadata["retrieved_at_utc"], "2026-04-01T12:00:00+00:00")

    def test_snapshot_and_raw_audits_retain_late_demand_evidence(self) -> None:
        day = date(2026, 3, 29)
        end = day + timedelta(days=1)
        valid = stamp("2026-03-29T00:00:00Z")
        late = cutoff(day) + timedelta(seconds=1)
        raw = build_rows(PriceHistory.from_series(self.prices), {}, {valid: [{"updated": late, "value": 1300.0, "source": "file"}]}, day, end)
        demand = {"valid_utc": valid, "area_code": COUNTRY, "demand_mw": 1300.0,
                  "source_update_utc": late, "retrieved_at_utc": None, "timing_evidence": "documented",
                  "version_id": "late", "raw_key": "file"}
        tables = {name: pa.Table.from_pylist([demand] if name == "demand" else [], schema=schema)
                  for name, schema in SCHEMAS.items()}
        replay = replay_snapshot(tables, day, end)
        for rows in (raw, replay):
            quarter = next(row for row in rows if row["delivery_utc"] == valid.isoformat())
            self.assertIsNone(quarter["demand_mw"])
            self.assertEqual(quarter["demand_screen"], "late_or_missing_update_or_value")
            self.assertEqual(quarter["demand_archive_versions"], 1)
            self.assertEqual(quarter["demand_archived_latest_update_utc"], late.isoformat())

    def test_missing_sources_and_targets_do_not_drop_rows(self) -> None:
        rows = build_rows(PriceHistory.from_series(self.prices), {"wind_speed_120m_hamburg": {}}, {}, date(2026, 3, 29), date(2026, 3, 30))
        self.assertEqual(len(rows), 92)
        self.assertEqual(sum(r["target_missing"] for r in rows), 90)
        self.assertTrue(all(r["demand_source_unavailable"] and r["weather_source_unavailable"] for r in rows))
        self.assertEqual(next(r["price_eur_mwh"] for r in rows if r["delivery_utc"] == "2026-03-29T00:00:00+00:00"), -25)

    def test_later_labels_do_not_change_features(self) -> None:
        day = date(2026, 3, 29)
        before = build_rows(PriceHistory.from_series(self.prices), {}, {}, day, day + timedelta(days=1))
        later_prices = {t: (100000 if t >= stamp("2026-03-29T00:00:00Z") else p) for t, p in self.prices.items()}
        after = build_rows(PriceHistory.from_series(later_prices), {}, {}, day, day + timedelta(days=1))
        features = [key for key in before[0] if key.startswith(("price_lag_", "price_day_"))]
        self.assertEqual([[r[k] for k in features] for r in before], [[r[k] for k in features] for r in after])
