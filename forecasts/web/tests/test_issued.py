"""Release failures must stay visible without hiding verified days in other releases."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from coppersushi.pipelines.forecast_series import ForecastPoint, WitnessedSeries
from coppersushi.pipelines.market_day import MarketDay
from forecasts.web import issued


class IssuedSnapshotTest(TestCase):
    def test_release_boundary_and_reader_failures(self) -> None:
        now = datetime(2026, 12, 3, 9, tzinfo=timezone.utc)
        start = date(2026, 11, 30)
        scheduler = Mock()
        pin = json.dumps(dict(bucket="private", key="settings", sha256="a" * 64, version_id="1"))
        scheduler.get_schedule.return_value = {
            "Target": {"Arn": "example:workflow:2", "Input": json.dumps({
                "Parameters": json.dumps({"config_pin": pin})})},
            "State": "ENABLED", "ScheduleExpression": "cron(0 11 * * ? *)",
            "ScheduleExpressionTimezone": "Europe/Berlin",
        }
        settings = Mock()
        settings.deadline.side_effect = lambda day: datetime.combine(
            day - timedelta(days=1), datetime.min.time(), timezone.utc) + timedelta(hours=10, minutes=15)
        edition = WitnessedSeries(date=now.date(), deadline=now, issued=now - timedelta(minutes=2),
                               observed=now - timedelta(minutes=1), edition_sha256="f" * 64,
                               fit="a" * 24, quantiles=[.025, .25, .5, .75, .975], points=[
                                   ForecastPoint(utc=q.to_pydatetime(), q={"prices": [0]*5, "reference": [1]*5}, actual=None)
                                   for q in MarketDay.on(now.date()).intervals()])
        with TemporaryDirectory() as directory, patch.object(issued, "datetime") as clock, \
                patch.object(issued.boto3, "client", return_value=scheduler), \
                patch.object(issued, "settings_from_pin", return_value=settings) as resolve, \
                patch.object(issued, "with_actuals", return_value=edition), \
                patch.object(issued, "public_edition", side_effect=[
                    ValueError("First-read receipt reached S3 after the deadline for 2026-12-01"),
                    ValueError("Issue for 2026-12-02 disagrees with its immutable fit"), edition]):
            clock.now.return_value = now
            missing = Path(directory) / "private-prior-release.json"
            result = issued.collect(start, {start: missing})
            settings.deadline.side_effect = ValueError("Live issuance needs a publication time")
            unknown = issued.collect(start, {start: missing})["days"]
            self.assertEqual(unknown[-1]["date"], "2026-12-03")
            self.assertIn("publication time", unknown[-1]["error"])
            clock.now.return_value = now.replace(hour=11)
            unknown = issued.collect(start, {})["days"]
            self.assertEqual(unknown[-1]["date"], "2026-12-04")
            self.assertIn("deadline unknown", unknown[-1]["error"])
        rows = result["days"]
        self.assertEqual([row["date"] for row in rows], ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"])
        self.assertIn("Release unavailable", rows[0]["error"])
        self.assertNotIn(str(missing), rows[0]["error"])
        self.assertIn("after the deadline", rows[1]["error"])
        self.assertIn("immutable fit", rows[2]["error"])
        self.assertEqual(rows[3]["edition_sha256"], "f" * 64)
        self.assertEqual(resolve.call_count, 3)
