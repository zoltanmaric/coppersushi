"""Round-trip the revisions used by model features under both timing policies."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import polars as pl

from forecasts.evaluation.selections import record_selections
from forecasts.evaluation.tests.test_evaluation import history, reader
from forecasts.market import cutoff, quarters
from forecasts.model.price_features import build_price_features


class SelectionTests(TestCase):
    def test_correction_received_after_cutoff(self) -> None:
        day = date(2026, 3, 20)
        prior = day - timedelta(days=1)
        deadline = cutoff(day)
        delivery = next(quarters(day, day + timedelta(days=1)))
        valid = next(quarters(prior, day))
        records = history(prior, day)
        old = dict(records["prices"][0], valid_utc=valid, timing_evidence="documented",
                   price_eur_mwh=50., version_id="old", source_update_utc=deadline-timedelta(hours=1),
                   retrieved_at_utc=deadline-timedelta(minutes=30))
        records["prices"] = [old, dict(old, version_id="correction", price_eur_mwh=80.,
                                      source_update_utc=deadline-timedelta(minutes=2),
                                      retrieved_at_utc=deadline+timedelta(minutes=2))]
        late = valid + timedelta(minutes=15)
        records["prices"].append(dict(old, valid_utc=late, version_id="late",
                                      source_update_utc=deadline+timedelta(minutes=1),
                                      retrieved_at_utc=deadline+timedelta(minutes=2)))
        with TemporaryDirectory() as temp:
            with record_selections(reader(records), Path(temp), "features", prior) as inputs:
                for live, expected in [(False, 80.), (True, 50.)]:
                    prices = inputs.price_history(day, deadline, live=live, earliest_day=prior)
                    self.assertEqual(build_price_features(prices, [delivery])["price_lag_1"].item(), expected)
            rows = pl.read_parquet(Path(temp) / "selections/features.parquet")
        selected = rows.filter(pl.col("valid_utc") == valid)
        self.assertEqual(selected["version_id"].to_list(), ["correction", "old"])
        self.assertEqual(selected["policy"].to_list(), ["historical", "receipt_required"])
        self.assertEqual(selected["cutoff_utc"].to_list(), [deadline, deadline])
        self.assertEqual(selected["price_eur_mwh"].to_list(), [80., 50.])
        missing = rows.filter(pl.col("version_id").is_null())
        self.assertEqual(missing.height, 190)
        self.assertEqual(missing.filter(pl.col("valid_utc") == late)["missing_reason"].to_list(),
                         ["source update after cutoff", "receipt after cutoff; source update after cutoff"])
        absent = missing.filter(pl.col("valid_utc") != late)
        self.assertEqual(absent["missing_reason"].unique().to_list(), ["no snapshot revision"])
