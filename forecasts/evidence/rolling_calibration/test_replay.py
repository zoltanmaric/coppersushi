"""Boundary regressions for the frozen rolling correction."""
from datetime import date, timedelta
import unittest

import numpy as np
import polars as pl
import pyarrow as pa

from forecasts.config import QUANTILES
from forecasts.evidence.rolling_calibration.run import WINDOW, correct_bounds, daily_offsets
from forecasts.inputs.schemas import SCHEMAS
from forecasts.inputs.selection import InputReader
from forecasts.market import BERLIN, cutoff, quarters


class CalibrationTest(unittest.TestCase):
    def test_window_uses_eligible_labels_across_clock_change(self) -> None:
        day = date(2026, 4, 1)
        times = list(quarters(day - WINDOW, day))
        self.assertEqual(len(times), 28 * 96 - 4)
        prices = [{"valid_utc": t, "source_update_utc": None, "retrieved_at_utc": None,
                   "timing_evidence": "assumed", "raw_key": "test", "version_id": str(i),
                   "price_eur_mwh": float(i)} for i, t in enumerate(times)]
        late = [{**row, "source_update_utc": cutoff(day) + timedelta(seconds=1),
                 "version_id": f"late-{i}", "price_eur_mwh": 10000.} for i, row in enumerate(prices)]
        forecasts = pl.DataFrame({"delivery_utc": times, "delivery_date": [t.astimezone(BERLIN).date() for t in times],
                                  **{f"prices_q{q}": np.full(len(times), q) for q in QUANTILES}})
        def reader(rows: list[dict]) -> InputReader:
            return InputReader({"prices": pa.Table.from_pylist(rows, schema=SCHEMAS["prices"])})
        result = daily_offsets(reader(prices + late), forecasts, day)
        expected = [0 if q == .5 else q * (len(times) - 1) - q for q in QUANTILES]
        np.testing.assert_allclose(result, expected)
        with self.assertRaisesRegex(ValueError, "for 2026-04-01.*1 missing quarters"):
            daily_offsets(reader(prices[1:] + late), forecasts, day)

    def test_crossed_bounds_nest_around_fixed_median(self) -> None:
        result = correct_bounds(np.array([[0., 1., 2., 3., 4.]]), np.array([6., 4., 0., -3., -6.]))
        np.testing.assert_array_equal(result, [[2., 2., 2., 2., 2.]])
