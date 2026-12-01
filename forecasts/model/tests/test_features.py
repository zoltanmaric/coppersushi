"""Price lags, summaries and calendar fields on the Berlin delivery grid."""
from collections.abc import Mapping
from datetime import date, datetime
import unittest

import polars as pl
import pyarrow as pa
from polars.testing import assert_frame_equal
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.inputs.selection import InputReader, select_records
from forecasts.inputs.tests.test_snapshot import history
from forecasts.model.features import build_day_ahead_price_features, historical_feature_request
from pandera.typing.polars import DataFrame

from forecasts.inputs.prices import PriceHistory, read_prices
from forecasts.inputs.sources import stamp
from forecasts.model.calendar import assemble_price_calendar, build_calendar_features, holidays
from forecasts.model.price_features import assemble_lag_features, build_price_features, match_lags


def price_history(values: Mapping[datetime, float | None]) -> DataFrame[PriceHistory]:
    """Build a validated selected-value table for synthetic feature tests."""
    return PriceHistory.validate(pl.DataFrame(
        {"valid_utc": list(values), "price_eur_mwh": list(values.values())},
        schema={"valid_utc": pl.Datetime("us", "UTC"), "price_eur_mwh": pl.Float64}))


class PriceFeatureTests(unittest.TestCase):
    def test_empty_history_preserves_delivery_rows_with_missing_features(self) -> None:
        delivery = [stamp("2026-03-29T00:00:00Z"), stamp("2026-03-29T01:00:00Z")]
        result = build_price_features(price_history({}), delivery)
        self.assertEqual(result["delivery_utc"].to_list(), delivery)
        self.assertTrue(all(result[name].null_count() == 2 for name in result.columns[1:]))
        self.assertEqual(build_price_features(price_history({}), []).height, 0)

    def test_autumn_daily_summary_counts_both_physical_quarters(self) -> None:
        prices = {stamp("2025-10-26T00:00:00Z"): 0.0, stamp("2025-10-26T01:00:00Z"): 20.0,
                  stamp("2025-10-26T02:00:00Z"): 40.0}
        result = build_price_features(price_history(prices), [stamp("2025-10-27T01:00:00Z")]).row(0, named=True)
        self.assertEqual(result["price_lag_1"], 10.0)
        self.assertEqual(result["price_day_1_mean"], 20.0)
        self.assertEqual(result["price_day_1_min"], 0.0)
        self.assertEqual(result["price_day_1_max"], 40.0)

    def test_autumn_lag_traces_both_contributing_revisions(self) -> None:
        observations = [
            {"valid_utc": stamp(timestamp), "price_eur_mwh": price, "version_id": revision,
             "raw_key": "raw/prices/archive", "timing_evidence": "assumed"}
            for timestamp, price, revision in [
                ("2025-10-26T00:00:00Z", 0.0, "first"),
                ("2025-10-26T01:00:00Z", 20.0, "second"),
                ("2025-10-26T02:00:00Z", 40.0, "later")]]
        selected = read_prices(pa.Table.from_pylist(observations, schema=SCHEMAS["prices"]))
        delivery = [stamp("2025-10-27T01:00:00Z")]
        matches = match_lags(selected, delivery)
        self.assertEqual(matches.select("lag_days", "version_id").rows(), [(1, "first"), (1, "second")])
        self.assertEqual(assemble_lag_features(selected, delivery, matches)["price_lag_1"].item(), 10)

    def test_spring_lag_leaves_nonexistent_quarters_empty(self) -> None:
        delivery = [stamp("2026-03-30T00:00:00Z"), stamp("2026-03-30T01:00:00Z")]
        prices = {stamp("2026-03-29T01:00:00Z"): 50.0}
        values = build_price_features(price_history(prices), delivery)["price_lag_1"].to_list()
        self.assertEqual(values, [None, 50])


class CalendarTests(unittest.TestCase):
    def test_join_matches_both_folds_by_physical_quarter(self) -> None:
        delivery = [stamp("2025-10-26T00:00:00Z"), stamp("2025-10-26T01:00:00Z")]
        prices = build_price_features(price_history({}), delivery)
        calendar = build_calendar_features(list(reversed(delivery)))
        rows = assemble_price_calendar(prices, calendar)
        self.assertEqual(rows.select("clock_fold", "quarter_of_day").rows(), [(0, 8), (1, 8)])
        with self.assertRaisesRegex(ValueError, "same delivery quarters"):
            assemble_price_calendar(prices, calendar.head(1))

    def test_nationwide_holidays(self) -> None:
        days = holidays(2026)
        for day in ["2026-04-03", "2026-04-06", "2026-05-14", "2026-05-25", "2026-10-03"]:
            self.assertIn(date.fromisoformat(day), days)
        self.assertNotIn(date(2026, 1, 6), days)
        self.assertEqual(len(days), 9)


class FeatureSelectionTests(unittest.TestCase):
    def test_post_cutoff_history_does_not_change_selected_versions_or_features(self) -> None:
        records = history()
        original = {n: records[n] for n in SCHEMAS}
        enlarged = {n: records[n] + records["append"][n] for n in SCHEMAS}
        day = date(2026, 3, 29)
        before = select_records(original, day)
        after = select_records(enlarged, day)
        self.assertEqual(before, after)
        self.assertEqual(before["weather"][0]["version_id"], "weather-before-future-valid")
        original_tables = {n: validate(n, pa.Table.from_pylist(original[n], schema=SCHEMAS[n])) for n in SCHEMAS}
        enlarged_tables = {n: validate(n, pa.Table.from_pylist(enlarged[n], schema=SCHEMAS[n])) for n in SCHEMAS}
        assert_frame_equal(build_day_ahead_price_features(InputReader(original_tables), (historical_feature_request(day, False),)),
                           build_day_ahead_price_features(InputReader(enlarged_tables), (historical_feature_request(day, False),)))

    def test_rejected_new_weather_location_does_not_expand_feature_inventory(self) -> None:
        records = history()
        original = {n: records[n] for n in SCHEMAS}
        extra = dict(records["append"]["weather"][0], location="unconfigured-location")
        enlarged = {n: records[n] + ([extra] if n == "weather" else []) for n in SCHEMAS}
        before = InputReader({n: pa.Table.from_pylist(original[n], schema=SCHEMAS[n]) for n in SCHEMAS})
        after = InputReader({n: pa.Table.from_pylist(enlarged[n], schema=SCHEMAS[n]) for n in SCHEMAS})
        assert_frame_equal(build_day_ahead_price_features(before, (historical_feature_request(date(2026, 3, 29), False),)),
                           build_day_ahead_price_features(after, (historical_feature_request(date(2026, 3, 29), False),)))
