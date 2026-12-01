"""Scores and the complete selection, fit and prediction boundaries."""
from forecasts.evaluation.contracts import Predictions, ScoredPredictions
from forecasts.model.contracts import FloatArray, Reference
from forecasts.inputs.input_types import Row
from forecasts.model.tables import Features
from kedro.pipeline import Pipeline
from polars.testing import assert_frame_equal
from forecasts.kedro.price_flow.pipeline_registry import register_pipelines
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.operations import execute
from pandera.errors import SchemaError
import polars as pl
from datetime import date, timedelta
from dataclasses import replace

from forecasts.config import BootstrapSettings, FEATURES, RunConfig
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import scoringrules

from forecasts.inputs.sources import COUNTRY, stamp
from forecasts.market import cutoff, quarters
from forecasts.evaluation.workflow import evaluate
from forecasts.model.features import build_day_ahead_price_features, historical_feature_requests, historical_feature_request, feature_matrix
from forecasts.model.prediction import predict_day
from forecasts.model.training import train_model, select_training_data
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.evaluation.score_pipeline import compare_forecasts, join_realised_prices
from forecasts.evaluation.scoring import metrics, paired_blocks, wis
from forecasts.inputs.selection import InputReader, LOCATIONS, select_records

ROOT = Path(__file__).resolve().parents[3]


def config() -> RunConfig:
    c = json.loads((ROOT / 'forecasts/run-config.json').read_text())
    c.update(features=FEATURES, history_start='2026-03-01', train_start='2026-03-15', reference_min_errors=96,
             reference_min_per_quarter=7, evaluation_start='2026-04-01', end_exclusive='2026-05-01')
    c['catboost'].update(iterations=8, depth=2)
    return RunConfig.from_dict(c)


def history(start: date = date(2026, 3, 1), end: date = date(2026, 3, 29)) -> dict[str, list[Row]]:
    records: dict[str, list[Row]] = {n: [] for n in SCHEMAS}
    for i, t in enumerate(quarters(start, end)):
        records['prices'].append(dict(valid_utc=t, source_update_utc=None, retrieved_at_utc=None, timing_evidence='assumed',
                                      version_id=f'price-{i}', raw_key='invented', price_eur_mwh=float(i % 96 - 30 + i // 96)))
    t = stamp('2026-03-29T00:00:00Z')
    common = dict(valid_utc=t, source_update_utc=cutoff(date(2026, 3, 29)) - timedelta(hours=1),
                  retrieved_at_utc=cutoff(date(2026, 3, 29)) - timedelta(minutes=30),
                  timing_evidence='witnessed', version_id='available-future', raw_key='invented')
    records['weather'].append(dict(common, source_valid_utc=t, location=sorted(LOCATIONS)[0], variable='temperature_2m',
                                   value=12., unit='°C', model='icon_eu', lead_hours=48, data_kind='forecast'))
    records['demand'].append(dict(common, area_code=COUNTRY, demand_mw=50000.))
    return records


def reader(records: dict[str, list[Row]]) -> InputReader:
    return InputReader({n: validate(n, pa.Table.from_pylist(v, schema=SCHEMAS[n])) for n, v in records.items()})


class EvaluationTests(unittest.TestCase):
    def test_delivery_date_at_configuration_boundary(self) -> None:
        from forecasts.kedro.price_flow.settings import CONFIG_LOADER_ARGS, CONFIG_LOADER_CLASS

        for overrides, expected in [({}, date(2026, 9, 30)), ({"delivery_date": "2026-03-29"}, date(2026, 3, 29))]:
            loader = CONFIG_LOADER_CLASS(str(ROOT / "forecasts/kedro/conf"), runtime_params=overrides,
                                         **CONFIG_LOADER_ARGS)
            self.assertEqual(loader["parameters"]["delivery_date"], expected)
        invalid = CONFIG_LOADER_CLASS(str(ROOT / "forecasts/kedro/conf"), runtime_params={"delivery_date": "tomorrow"},
                                      **CONFIG_LOADER_ARGS)
        with self.assertRaises(ValueError):
            invalid["parameters"]

    def test_training_and_inference_features_match_for_same_delivery_day(self) -> None:
        pipelines = register_pipelines()
        def through(pipeline: str, output: str) -> Pipeline:
            graph = pipelines[pipeline]
            return (graph - graph.only_nodes_with_namespaces(["prepare_price_history"])).to_outputs(output)

        training = through("training", "train_archive_fit.training_rows")
        inference = through("inference", "requested_price_features")
        detail = through("issue_detail", "requested_price_features")
        self.assertEqual(inference.nodes, detail.nodes)
        from forecasts.model.features import period_feature_operation
        feature_functions = {node.func for node in period_feature_operation().nodes}
        for graph in [training, inference, pipelines["__default__"]]:
            self.assertTrue(feature_functions <= {node.func for node in graph.nodes})
        for day, expected_quarters in [(date(2026, 3, 29), 92), (date(2025, 10, 26), 100)]:
            with self.subTest(day=day):
                next_fit = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
                settings = replace(config(), history_start=day.replace(day=1) - timedelta(days=15),
                                   train_start=day.replace(day=1) - timedelta(days=1), evaluation_start=day,
                                   end_exclusive=next_fit + timedelta(days=1))
                prices = reader(history(settings.history_start, settings.end_exclusive))
                inputs = dict(price_snapshot=prices.price_snapshot, forecast_run_config=settings)
                window = execute(training, **inputs, **{"params:delivery_date": next_fit})
                issued = execute(inference, **inputs, **{"params:delivery_date": day,
                                                         "params:require_complete": True})
                assert isinstance(window, pl.DataFrame) and isinstance(issued, pl.DataFrame)
                same_day = window.filter(pl.col("delivery_date") == day).drop("target")
                self.assertEqual(same_day.height, expected_quarters)
                assert_frame_equal(same_day, issued, check_exact=True)
                backtest_features = pipelines["__default__"].to_outputs("day_ahead_price_features")
                period = execute(backtest_features, verified_price_snapshot=prices.price_snapshot,
                                 forecast_run_config=settings)
                assert isinstance(period, pl.DataFrame)
                assert_frame_equal(issued, period.filter(pl.col("delivery_date") == day), check_exact=True)

    def test_default_graph_shares_features_and_scores_fixed_predictions(self) -> None:
        from forecasts.evaluation.workflow import backtest_pipeline
        graph = register_pipelines()["__default__"]
        self.assertEqual(graph.nodes, backtest_pipeline().nodes)
        consumers = graph.only_nodes_with_inputs("day_ahead_price_features").nodes
        self.assertEqual({node.namespace for node in consumers}, {"train_model", "forecast_delivery_days"})
        predict, = graph.only_nodes_with_outputs("day_ahead_forecasts").nodes
        self.assertNotIn("verified_price_snapshot", predict.inputs)
        score, = graph.only_nodes_with_outputs("evaluate_forecasts.scored_predictions").nodes
        self.assertIn("verified_price_snapshot", score.inputs)
        self.assertIn("day_ahead_forecasts", score.inputs)

    def test_replay_selects_fit_across_month_boundary(self) -> None:
        from forecasts.kedro.price_flow.datasets import PublishedFit
        from forecasts.kedro.price_flow.pipeline_registry import _validate_fit

        settings = replace(config(), evaluation_start=date(2026, 9, 20), end_exclusive=date(2026, 10, 5))
        window = required_training_window(date(2026, 9, 30), settings.train_start)
        self.assertEqual(window.end_exclusive, date(2026, 9, 1))
        self.assertEqual(window, required_training_window(date(2026, 9, 1), settings.train_start))
        fit = PublishedFit({}, {}, window, config(), "september")
        self.assertIs(_validate_fit(fit, window, settings), fit)
        october = required_training_window(date(2026, 10, 1), settings.train_start)
        self.assertEqual(october.end_exclusive, date(2026, 10, 1))
        with self.assertRaisesRegex(ValueError, "training window"):
            _validate_fit(fit, october, settings)
        with self.assertRaisesRegex(ValueError, "configuration"):
            _validate_fit(fit, window, replace(settings, reference_min_errors=192))

    def test_feature_contract_preserves_clocks_and_rejects_leaked_outcomes(self) -> None:
        table = build_day_ahead_price_features(reader(history()), (historical_feature_request(date(2026, 3, 29), False),))
        self.assertEqual(table.height, 92)
        self.assertEqual(table.schema['delivery_date'], pl.Date)
        self.assertEqual(table.schema['delivery_utc'], pl.Datetime('us', 'UTC'))
        self.assertNotIn('price_eur_mwh', table.columns)
        self.assertNotIn('target_missing', table.columns)
        # Inputs cannot silently become labels or carry a contradictory clock.
        with self.assertRaises(SchemaError):
            Features.validate(table.with_columns(pl.lit(42.).alias('price_eur_mwh')))
        with self.assertRaises(SchemaError):
            Features.validate(table.with_columns(pl.lit(date(2026, 3, 30)).alias('delivery_date')))
        with self.assertRaises(SchemaError):
            Features.validate(table.drop('price_lag_1_missing'))

    def test_wis_known_cases_and_independent_reference(self) -> None:
        q = np.array([[-2., -1., 0., 1., 2.]] * 4)
        y = np.array([0., 3., -3., 1.])
        np.testing.assert_allclose(wis(y, q), [.24, 2.04, 2.04, .44])
        intervals = scoringrules.interval_score(y, q[:, [1, 0]], q[:, [3, 4]],
                                                np.array([.5, .05]), backend='numpy')
        reference = (.5 * abs(y - q[:, 2]) + intervals @ np.array([.25, .025])) / 2.5
        np.testing.assert_allclose(wis(y, q), reference)

    def test_metrics_equal_day_weighting_retains_clock_change_counts(self) -> None:
        y = np.zeros(196)
        q = np.array([[-1, -1, 0, 1, 1]] * 196)
        y[:100] = 2
        result = metrics(y, q, [date(2025, 10, 26)] * 100 + [date(2025, 10, 27)] * 96)
        self.assertAlmostEqual(result['coverage_95'], 96 / 196)
        self.assertEqual(result['daily_coverage_95'], .5)
        self.assertEqual(result['rows'], 196)

    def test_block_comparison_reproducible_and_does_not_bridge_gaps(self) -> None:
        days = [date(2026, 1, d) for d in list(range(1, 8)) + list(range(20, 27))]
        y = np.zeros(14)
        ref = np.zeros((14, 5))
        pred = np.ones((14, 5))
        settings = BootstrapSettings(seed=3, samples=100, block_days=7)
        a = paired_blocks(y, dict(reference=ref, model=pred), days, settings)
        self.assertEqual(a, paired_blocks(y, dict(reference=ref, model=pred), days, settings))
        self.assertEqual(a['model']['ci_95'], [1., 1.])
        short = paired_blocks(y[:2], dict(reference=ref[:2], model=pred[:2]), days[:2], settings)
        self.assertEqual(short['model']['wis_difference'], 1.)
        self.assertIsNone(short['model']['ci_95'])
        self.assertIn('7 delivery days', short['model']['ci_unavailable_reason'])

    def test_late_candidates_do_not_change_selection_fitting_calibration_or_predictions(self) -> None:
        c, before = config(), history()
        fit_day = date(2026, 3, 29)
        after = {n: list(v) for n, v in before.items()}
        late = cutoff(fit_day) + timedelta(hours=1)
        after['prices'].append(dict(before['prices'][1500], source_update_utc=late, version_id='late-revision', price_eur_mwh=99999.))
        after['prices'].append(dict(before['prices'][0], valid_utc=stamp('2026-03-29T00:00:00Z'),
                                    source_update_utc=late, version_id='new-label', price_eur_mwh=99999.))
        after['weather'].append(dict(before['weather'][0], source_update_utc=late, version_id='late-forecast', value=999.))
        after['weather'].append(dict(before['weather'][0], version_id='realised', data_kind='realised', value=999.))
        after['demand'].append(dict(before['demand'][0], source_update_utc=late, version_id='late-demand', demand_mw=999999.))
        self.assertEqual(select_records(before, fit_day), select_records(after, fit_day))
        self.assertEqual(select_records(after, fit_day)['weather'][0]['version_id'], 'available-future')
        outcomes = []
        with tempfile.TemporaryDirectory() as temporary:
            for i, records in enumerate([before, after]):
                r = reader(records)
                features = build_day_ahead_price_features(r, historical_feature_requests(c.history_start, fit_day, complete_from=c.train_start))
                training = select_training_data(r, features, fit_day, date(2026, 3, 15))
                fitted = train_model(r, features, TrainingWindow(start=c.train_start, end_exclusive=fit_day), c, Path(temporary) / str(i))
                self.assertFalse(fitted.failures)
                outcomes.append((feature_matrix(training, FEATURES['prices']), training['target'].to_numpy(), fitted.reference,
                                 predict_day(build_day_ahead_price_features(r, (historical_feature_request(fit_day, True),)), fitted.models, fitted.reference, c)))
        np.testing.assert_allclose(outcomes[0][0], outcomes[1][0], equal_nan=True)
        np.testing.assert_array_equal(outcomes[0][1], outcomes[1][1])
        self.assertEqual(outcomes[0][2], outcomes[1][2])
        for name in outcomes[0][3].ordered:
            np.testing.assert_allclose(outcomes[0][3].ordered[name], outcomes[1][3].ordered[name],
                                       atol=c.tolerance.absolute, rtol=c.tolerance.relative)

    def test_saved_models_reproduce_monthly_predictions_and_scoring_truth_flags(self) -> None:
        c = config()
        c = replace(c, history_start=date(2026, 1, 1), train_start=date(2026, 1, 15),
                    evaluation_start=date(2026, 3, 1), end_exclusive=date(2026, 4, 1),
                    bootstrap=replace(c.bootstrap, samples=10))
        records = history(c.history_start, c.end_exclusive)
        r = reader({"prices": records["prices"]})
        with tempfile.TemporaryDirectory() as temporary:
            original, restored = Path(temporary) / 'original', Path(temporary) / 'restored'
            report = evaluate(r, c, original)
            replay = evaluate(r, c, restored, restore_models=original / 'models')
            self.assertEqual(report, replay)
            self.assertEqual(set(report["metrics"]), {"prices", "reference"})
            self.assertEqual(set(report["comparison"]), {"prices"})
            self.assertEqual(report["fallback_rows"], {})
            self.assertEqual({path.name for path in (original / "models").rglob("*.cbm")}, {"prices.cbm"})
            unscored = pl.read_parquet(original / "evaluation_predictions.parquet")
            self.assertNotIn("target", unscored.columns)
            self.assertEqual(unscored["fold"].unique().to_list(), [date(2026, 3, 1)])
            # Issue the same DST day independently using the fit preserved by the backtest.
            from forecasts.evaluation.fit_dataset import FitBundleDataset
            from forecasts.kedro.price_flow.datasets import PublishedFit
            day = date(2026, 3, 29)
            window = required_training_window(day, c.train_start)
            fit = FitBundleDataset(original).load().fits[window.end_exclusive]
            published = PublishedFit(fit.models, fit.reference, window, c, fit.record.fit_id)
            named = register_pipelines()["inference"]
            issued = execute(named - named.only_nodes_with_namespaces(["prepare_price_history"]),
                             price_snapshot=r.price_snapshot, forecast_run_config=c, published_fit=published,
                             **{"params:delivery_date": day, "params:require_complete": True})
            assert isinstance(issued, pl.DataFrame)
            assert_frame_equal(issued, unscored.filter(pl.col("delivery_date") == day), check_exact=True)
            fresh_fit, = json.loads((original / "fit_diagnostics.json").read_bytes())
            labels = pl.read_parquet(original / "fit_labels/2026-03-01.parquet")
            examples = pl.read_parquet(original / "training_rows/2026-03-01.parquet")
            self.assertEqual(examples.height, fresh_fit["training_rows"])
            self.assertEqual(examples["delivery_date"].max(), date(2026, 2, 28))
            paired = examples.join(labels.select("valid_utc", "price_eur_mwh"), left_on="delivery_utc",
                                   right_on="valid_utc", how="left", validate="1:1")
            self.assertTrue(paired["target"].equals(paired["price_eur_mwh"]))
            restored_fit, = json.loads((restored / "fit_diagnostics.json").read_bytes())
            self.assertEqual(fresh_fit, restored_fit)
            self.assertEqual((restored / "models/2026-03-01/prices.cbm").read_bytes(),
                             (original / "models/2026-03-01/prices.cbm").read_bytes())
            before = pq.read_table(original / 'predictions.parquet').to_pydict()
            self.assertEqual(before, pq.read_table(restored / 'predictions.parquet').to_pydict())
            self.assertEqual(len(before['target']), 2972)
            self.assertTrue(all(v is not None for v in before['target']))
            self.assertEqual(set(before['target_missing']), {0})
            self.assertEqual(report['missing_truth'], 0)
            scored = pl.read_parquet(original / 'predictions.parquet')
            partial = replace(c, evaluation_start=date(2026, 3, 10), end_exclusive=date(2026, 3, 11))
            partial_dir = Path(temporary) / "partial"
            one_day = evaluate(r, partial, partial_dir, restore_models=original / "models")
            prices, reference = (one_day["metrics"][name]["wis"] for name in ("prices", "reference"))
            self.assertAlmostEqual(one_day["comparison"]["prices"]["wis_difference"], prices - reference)
            self.assertIsNone(one_day["comparison"]["prices"]["ci_95"])
            expected = scored.filter((pl.col("delivery_date") >= partial.evaluation_start)
                                     & (pl.col("delivery_date") < partial.end_exclusive))
            assert_frame_equal(pl.read_parquet(partial_dir / "predictions.parquet"), expected)
            ScoredPredictions.validate(scored)
            from forecasts.evaluation.fit_dataset import FitBundleDataset
            published = FitBundleDataset(original).load()
            with self.assertRaisesRegex(ValueError, "2876 missing quarters"):
                compare_forecasts(ScoredPredictions.validate(scored.head(96)), published, c)
            missing_target = scored.with_columns(
                pl.when(pl.int_range(pl.len()) == 0).then(None).otherwise(pl.col("target")).alias("target"),
                (pl.int_range(pl.len()) == 0).cast(pl.Int64).alias("target_missing"))
            with self.assertRaisesRegex(ValueError, "Missing realised scoring target for 1 quarter"):
                compare_forecasts(ScoredPredictions.validate(missing_target), published, c)
            crossed = scored.with_columns((pl.col("prices_raw_q0.25") + 1).alias("prices_raw_q0.025"))
            crossed_report = compare_forecasts(ScoredPredictions.validate(crossed), published, c)
            self.assertEqual(crossed_report["raw_crossing_rows"], {"prices": len(scored)})
            self.assertEqual(crossed_report["raw_crossing_fraction"], {"prices": 1.})
            rows = Predictions.validate(scored.drop("target", "target_missing"))
            incomplete_truth = r.price_snapshot.filter(pl.col("valid_utc") != rows["delivery_utc"][-1])
            with self.assertRaisesRegex(ValueError, "Realised SMARD prices.*1 missing quarter"):
                join_realised_prices(rows, incomplete_truth, c, published)
            fallback = Predictions.validate(rows.with_columns(pl.lit("reference").alias("selected_model")))
            with self.assertRaisesRegex(ValueError, "rejects a fallback on 2026-03-01"):
                join_realised_prices(fallback, r.price_snapshot, c, published)
            missing_input = Predictions.validate(rows.with_columns(
                pl.when(pl.int_range(0, pl.len()) == 0).then(1).otherwise(pl.col("price_lag_1_missing"))
                .alias("price_lag_1_missing")
            ))
            with self.assertRaisesRegex(ValueError, "missing input price_lag_1 on 2026-03-01"):
                join_realised_prices(missing_input, r.price_snapshot, c, published)
            with self.assertRaises(SchemaError):
                ScoredPredictions.validate(scored.with_columns(pl.lit(1).cast(pl.Int64).alias('target_missing')))
            with self.assertRaises(SchemaError):
                ScoredPredictions.validate(scored.with_columns(pl.lit(float('inf')).alias('prices_q0.5')))
            with self.assertRaises(SchemaError):
                ScoredPredictions.validate(scored.with_columns((pl.col('prices_q0.975') + 1).alias('prices_q0.025')))

    def test_prediction_requires_complete_prices_and_the_selected_model(self) -> None:
        c = config()
        day = date(2026, 3, 29)
        records = history()
        rows = build_day_ahead_price_features(reader(records), (historical_feature_request(day, True),))
        class Model:
            def predict(self, x: FloatArray) -> FloatArray:
                return np.tile([2., -2., 0., -1., 1.], (len(x), 1))
        reference: Reference = dict(medians={q: -5. for q in range(96)}, offsets=[-2, -1, 0, 1, 2],
                                    calibration_rows=96, excluded_rows=0)
        models = {name: Model() for name in FEATURES}
        forecast = predict_day(rows, models, reference, c)
        self.assertEqual(forecast.selected_model, "prices")
        self.assertEqual(forecast.crossings["prices"], 92)
        self.assertEqual(set(forecast.ordered), {"prices", "reference"})
        self.assertFalse(any(key.startswith(("weather_", "demand_")) for key in rows.columns))
        partial = Features.validate(rows.with_columns(
            pl.when(pl.int_range(0, pl.len()) == 1).then(None).otherwise(pl.col("price_lag_1")).alias("price_lag_1")
        ).with_columns(pl.col("price_lag_1").is_null().cast(pl.Int64).alias("price_lag_1_missing")))
        with self.assertRaisesRegex(ValueError, "SMARD prices.*2026-03-29"):
            predict_day(partial, models, reference, c)
        models.pop("prices")
        with self.assertRaisesRegex(ValueError, "prices prediction failed for 2026-03-29"):
            predict_day(rows, models, reference, c)

    def test_physical_price_gaps_fail_but_nonexistent_spring_lags_are_valid(self) -> None:
        day = date(2026, 3, 30)
        records = history(end=day)
        rows = build_day_ahead_price_features(reader(records), (historical_feature_request(day, True),))
        self.assertEqual(rows["price_lag_1"].null_count(), 4)
        missing = stamp("2026-03-29T01:00:00Z")
        records["prices"] = [row for row in records["prices"] if row["valid_utc"] != missing]
        with self.assertRaisesRegex(ValueError, "Eligible prices.*2026-03-30.*1 missing quarter"):
            build_day_ahead_price_features(reader(records), (historical_feature_request(day, True),))

    def test_training_failure_never_writes_a_fitted_model(self) -> None:
        c = config()
        day = date(2026, 3, 29)
        records = history()
        r = reader(records)
        features = build_day_ahead_price_features(r, historical_feature_requests(c.history_start, day, complete_from=c.train_start))
        with tempfile.TemporaryDirectory() as temporary, patch("forecasts.model.training.CatBoostRegressor.fit",
                                                               side_effect=ValueError("failed training")):
            out = Path(temporary) / "models"
            with self.assertRaisesRegex(ValueError, "prices CatBoost fit failed for 2026-03-29"):
                train_model(r, features, TrainingWindow(start=c.train_start, end_exclusive=day), c, out)
            self.assertFalse(out.exists())
        with self.assertRaisesRegex(ValueError, "Eligible SMARD training labels.*1 missing quarter"):
            records["prices"].pop()
            select_training_data(reader(records), features, day, c.train_start)


if __name__ == '__main__':
    unittest.main()
