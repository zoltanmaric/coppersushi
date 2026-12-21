"""Scores and the complete selection, fit and prediction boundaries."""
from forecasts.inference.contracts import Predictions
from forecasts.evaluation.contracts import ForecastsWithActuals
from forecasts.model.contracts import FloatArray, Predictor, Reference
from forecasts.inputs.input_types import Row
from forecasts.model.tables import Features
from kedro.framework.project import configure_project
from kedro.io import DatasetError
from kedro.pipeline import Pipeline
from polars.testing import assert_frame_equal
from forecasts.training.fit_records import TRAIN_MODEL_VERSIONS_NAMESPACE
from forecasts.evaluation.pipeline import EVALUATE_MODEL_VERSIONS_NAMESPACE
from forecasts.evaluation.forecast_pipeline import FORECAST_DAY_AHEAD_PRICES_NAMESPACE
from forecasts.model.features import BUILD_DAY_AHEAD_FEATURES_NAMESPACE
from forecasts.pipeline_names import PipelineName
from forecasts.pipeline_registry import register_pipelines
from forecasts.model.window import required_training_window
from forecasts.model.operations import execute
from pandera.errors import SchemaError
import polars as pl
from datetime import date, datetime, timedelta
from dataclasses import replace

from forecasts.config import BootstrapSettings, FEATURES, RunConfig
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import scoringrules

from forecasts.inputs.sources import COUNTRY, stamp
from forecasts.market import cutoff, quarters
from forecasts.evaluation.workflow import evaluate
from forecasts.model.features import build_day_ahead_price_features, historical_feature_request
from forecasts.model.prediction import predict_day
from forecasts.training.fit import PublishedFit
from forecasts.inference.pipeline import run_inference
from forecasts.training.pipeline import run_training
from forecasts.inputs.schemas import PriceVersions, SCHEMAS, validate
from forecasts.evaluation.score_pipeline import score_forecasts, join_price_actuals
from forecasts.evaluation.scoring import metrics, paired_blocks, wis
from forecasts.inputs.selection import InputReader, LOCATIONS, select_records

ROOT = Path(__file__).resolve().parents[2]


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
    @classmethod
    def setUpClass(cls) -> None:
        configure_project("forecasts")

    def test_registered_workflows_and_default_alias(self) -> None:
        graphs = register_pipelines()
        self.assertEqual(set(graphs), {
            "__default__", "backtest", "backtest_from_sources", "training", "inference",
            "evaluate_model_versions", "inspect_delivery_interval", "score_issued_forecast", "prepare_observatory_edition",
        })
        self.assertIs(graphs[PipelineName.DEFAULT], graphs[PipelineName.BACKTEST])

    def test_issued_scoring_uses_latest_truth_and_rejects_missing_quarters(self) -> None:
        from forecasts.execution.issued_quality import record_quality
        from forecasts.operations.settings import Settings

        day = date(2026, 3, 29)
        snapshot_id = "a" * 64
        prices = history(day, day + timedelta(days=1))["prices"]
        for row in prices:
            row["price_eur_mwh"] = 10.0
        edition = {
            "fit_receipt": {"registration": {"name": "de-lu", "version": 1, "fit": {
                "bucket": "forecasts", "key": "fit.json", "version_id": "v1", "sha256": "b" * 64,
            }}},
            "model_version_id": "fit-1", "mode": "live",
            "quarters": [{"delivery_utc": row["valid_utc"].isoformat(), "prices": [10.0] * 5,
                          "reference": [0.0] * 5} for row in prices],
        }
        revised = dict(prices[0], price_eur_mwh=20.0, version_id="revised",
                       source_update_utc=cutoff(day) + timedelta(days=1))
        complete = pa.Table.from_pylist([*prices, revised], schema=SCHEMAS["prices"])
        incomplete = pa.Table.from_pylist(prices[1:], schema=SCHEMAS["prices"])
        settings = Mock(spec=Settings, mlflow_app="http://tracking.invalid", replay=None)
        snapshot = Path("snapshot")
        manifest = {"snapshot_id": snapshot_id}
        with (patch("forecasts.execution.issued_quality.read", return_value=edition) as read_edition,
              patch("forecasts.execution.issued_quality.read_local", side_effect=[
                  (manifest, {"prices": complete}), (manifest, {"prices": incomplete}),
              ]) as read_snapshot,
              patch("forecasts.execution.issued_quality.mlflow") as mlflow):
            client = mlflow.MlflowClient.return_value
            client.create_run.return_value.info.run_id = "scored"
            self.assertEqual(record_quality(settings, day, snapshot), "scored")
            read_snapshot.assert_called_with(snapshot)
            scores = {call.args[1]: call.args[2] for call in client.log_metric.call_args_list}
            self.assertEqual(scores["prices.rows"], 92)
            self.assertAlmostEqual(scores["prices.median_mae"], 10 / 92)
            self.assertAlmostEqual(scores["reference.median_mae"], 10 + 10 / 92)
            self.assertEqual(client.create_run.call_args.kwargs["tags"]["truth_snapshot_id"], snapshot_id)
            with self.assertRaisesRegex(ValueError, f"truth snapshot {snapshot_id} lacks 1 outcomes, first"):
                record_quality(settings, day, snapshot)
            client.create_run.assert_called_once()
            read_edition.reset_mock()
            settings.replay = "historical"
            with self.assertRaisesRegex(ValueError, "witnessed live edition"):
                record_quality(settings, day, snapshot)
            read_edition.assert_not_called()

    def test_delivery_date_at_configuration_boundary(self) -> None:
        from forecasts.settings import CONFIG_LOADER_ARGS, CONFIG_LOADER_CLASS

        for overrides, expected in [({}, date(2026, 9, 30)), ({"delivery_date": "2026-03-29"}, date(2026, 3, 29))]:
            loader = CONFIG_LOADER_CLASS(str(ROOT / "forecasts/conf"), runtime_params=overrides,
                                         **CONFIG_LOADER_ARGS)
            self.assertEqual(loader["parameters"]["delivery_date"], expected)
        invalid = CONFIG_LOADER_CLASS(str(ROOT / "forecasts/conf"), runtime_params={"delivery_date": "tomorrow"},
                                      **CONFIG_LOADER_ARGS)
        with self.assertRaises(ValueError):
            invalid["parameters"]
        live = CONFIG_LOADER_CLASS(str(ROOT / "forecasts/conf"), runtime_params={"issue_time": "2026-03-28T10:00:00Z"},
                                   **CONFIG_LOADER_ARGS)
        with self.assertRaisesRegex(ValueError, "requires a historical issue cutoff"):
            live["parameters"]

    def test_training_and_inference_features_match_for_same_delivery_day(self) -> None:
        pipelines = register_pipelines()
        training = pipelines[PipelineName.TRAINING].to_outputs("train_model_version.training_examples")
        inference = pipelines[PipelineName.INFERENCE].to_outputs("inference.day_ahead_features")
        from forecasts.model.features import build_day_ahead_features
        feature_functions = {node.func for node in build_day_ahead_features("prices", "quarters", "features", "test").nodes}
        for graph in [training, inference, pipelines[PipelineName.DEFAULT]]:
            self.assertEqual(feature_functions, {node.func for node in graph.nodes
                                                 if node.namespace == BUILD_DAY_AHEAD_FEATURES_NAMESPACE})
        for day, expected_quarters in [(date(2026, 3, 29), 92), (date(2025, 10, 26), 100)]:
            with self.subTest(day=day):
                next_fit = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
                settings = replace(config(), history_start=day.replace(day=1) - timedelta(days=15),
                                   train_start=day.replace(day=1) - timedelta(days=1), evaluation_start=day,
                                   end_exclusive=next_fit + timedelta(days=1))
                prices = reader(history(settings.history_start, settings.end_exclusive))
                inputs = dict(price_history=prices.price_snapshot, forecast_run_config=settings)
                window = execute(training, **inputs, **{"params:delivery_date": next_fit})
                issued = execute(inference, **inputs, **{"params:delivery_date": day,
                                                         "params:require_complete": True, "params:issue_time": None})
                assert isinstance(window, pl.DataFrame) and isinstance(issued, pl.DataFrame)
                same_day = window.filter(pl.col("delivery_date") == day).drop("target")
                self.assertEqual(same_day.height, expected_quarters)
                assert_frame_equal(same_day, issued, check_exact=True)
                backtest_features = pipelines[PipelineName.DEFAULT].to_outputs("backtest.day_ahead_features")
                period = execute(backtest_features, verified_price_snapshot=prices.price_snapshot,
                                 forecast_run_config=settings)
                assert isinstance(period, pl.DataFrame)
                assert_frame_equal(issued, period.filter(pl.col("delivery_date") == day), check_exact=True)

    def test_default_graph_shares_features_and_scores_fixed_predictions(self) -> None:
        from forecasts.backtest.pipeline import create_pipeline
        graph = register_pipelines()[PipelineName.DEFAULT]
        self.assertEqual(graph.nodes, create_pipeline().nodes)
        consumers = graph.only_nodes_with_inputs("backtest.day_ahead_features").nodes
        self.assertEqual({node.namespace for node in consumers}, {
            TRAIN_MODEL_VERSIONS_NAMESPACE, f"{EVALUATE_MODEL_VERSIONS_NAMESPACE}.{FORECAST_DAY_AHEAD_PRICES_NAMESPACE}",
        })
        predict, = graph.only_nodes_with_outputs("backtest.day_ahead_forecasts").nodes
        self.assertNotIn("verified_price_snapshot", predict.inputs)
        score, = graph.only_nodes_with_outputs("evaluate_forecasts.forecasts_with_actuals").nodes
        self.assertIn("verified_price_snapshot", score.inputs)
        self.assertIn("backtest.day_ahead_forecasts", score.inputs)

    def test_replay_selects_fit_across_month_boundary(self) -> None:
        from forecasts.inference.pipeline import _validate_fit

        settings = replace(config(), evaluation_start=date(2026, 9, 20), end_exclusive=date(2026, 10, 5))
        window = required_training_window(date(2026, 9, 30), settings.train_start)
        self.assertEqual(window.end_exclusive, date(2026, 9, 1))
        self.assertEqual(window, required_training_window(date(2026, 9, 1), settings.train_start))
        fit = PublishedFit({}, {"medians": {}, "offsets": [], "calibration_rows": 0, "excluded_rows": 0}, window, config(), "september")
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
        c = config()
        fit_day = c.evaluation_start
        before = history(end=fit_day)
        after = {n: list(v) for n, v in before.items()}
        late = cutoff(fit_day) + timedelta(hours=1)
        after['prices'].append(dict(before['prices'][1500], source_update_utc=late, version_id='late-revision', price_eur_mwh=99999.))
        after['prices'].append(dict(before['prices'][0], valid_utc=stamp('2026-03-29T00:00:00Z'),
                                    source_update_utc=late, version_id='new-label', price_eur_mwh=99999.))
        after['weather'].append(dict(before['weather'][0], source_update_utc=late, version_id='late-forecast', value=999.))
        after['weather'].append(dict(before['weather'][0], version_id='realised', data_kind='realised', value=999.))
        after['demand'].append(dict(before['demand'][0], source_update_utc=late, version_id='late-demand', demand_mw=999999.))
        weather_day = date(2026, 3, 29)
        self.assertEqual(select_records(before, weather_day), select_records(after, weather_day))
        self.assertEqual(select_records(after, weather_day)['weather'][0]['version_id'], 'available-future')
        outcomes = []
        training_rows = register_pipelines()[PipelineName.TRAINING].to_outputs("train_model_version.training_examples")
        for records in (before, after):
            prices = reader(records)
            rows = execute(training_rows, price_history=prices, forecast_run_config=c, **{"params:delivery_date": fit_day})
            assert isinstance(rows, pl.DataFrame)
            fitted = run_training(prices, c, fit_day)
            fit = PublishedFit(fitted.models, fitted.reference, fitted.window, fitted.config, "fixture")
            forecast = run_inference(prices, fit, historical_feature_request(fit_day, True))
            outcomes.append((rows, fit.reference, forecast))
        original, revised = outcomes
        assert_frame_equal(original[0], revised[0], check_exact=True)
        self.assertEqual(original[1], revised[1])
        assert_frame_equal(original[2], revised[2], abs_tol=c.tolerance.absolute, rel_tol=c.tolerance.relative)

    def test_saved_models_reproduce_monthly_predictions_and_scoring_truth_flags(self) -> None:
        c = config()
        c = replace(c, history_start=date(2026, 1, 1), train_start=date(2026, 1, 15),
                    evaluation_start=date(2026, 3, 1), end_exclusive=date(2026, 4, 1),
                    bootstrap=replace(c.bootstrap, samples=10))
        records = history(c.history_start, c.end_exclusive)
        r = reader({"prices": records["prices"]})
        with tempfile.TemporaryDirectory() as temporary:
            original, restored = Path(temporary) / 'original', Path(temporary) / 'restored'
            repeated = AssertionError("A fresh feature table should be built only once")
            with (patch("forecasts.datasets.verify_saved_features", side_effect=repeated),
                  patch("forecasts.model.feature_evidence.verify_saved_features", side_effect=repeated)):
                report = evaluate(r, c, original)
            replay = evaluate(r, c, restored, restore_models=original / 'models')
            self.assertEqual(report, replay)
            from forecasts.model.feature_evidence import read_feature_artifact
            feature_file = original / "features.parquet"
            original_features = pl.read_parquet(feature_file)
            altered = Path(temporary) / "changed.parquet"
            original_features.with_columns((pl.col("price_lag_1") + 10).alias("price_lag_1")).write_parquet(
                altered, metadata=pl.read_parquet_metadata(feature_file))
            with self.assertRaisesRegex(ValueError, "forecast.features_sha256"):
                read_feature_artifact(altered.read_bytes(), r.price_snapshot, c, altered)
            changed = list(records["prices"])
            changed[-1] = {**changed[-1], "price_eur_mwh": changed[-1]["price_eur_mwh"] + 10}
            with self.assertRaisesRegex(DatasetError, "price revisions differ from the producing run"):
                evaluate(reader({"prices": changed}), c, Path(temporary) / "wrong-truth", restore_models=original / "models")
            self.assertEqual(set(report["metrics"]), {"prices", "reference"})
            self.assertEqual(set(report["comparison"]), {"prices"})
            self.assertEqual(report["fallback_rows"], {})
            self.assertEqual({path.name for path in (original / "models").rglob("*.cbm")}, {"prices.cbm"})
            unscored = pl.read_parquet(original / "evaluation_predictions.parquet")
            self.assertNotIn("target", unscored.columns)
            self.assertEqual(unscored["fold"].unique().to_list(), [date(2026, 3, 1)])
            # Issue the same DST day independently using the fit preserved by the backtest.
            from forecasts.backtest.fit_dataset import FitBundleDataset
            from forecasts.datasets import PublishedFit
            day = date(2026, 3, 29)
            window = required_training_window(day, c.train_start)
            fit = FitBundleDataset(original).load().fits[window.end_exclusive]
            published = PublishedFit(fit.models, fit.reference, window, c, fit.record.model_version_id)
            named = register_pipelines()[PipelineName.INFERENCE]
            issued = execute(named, price_history=r.price_snapshot, forecast_run_config=c, published_model_version=published,
                             **{"params:delivery_date": day, "params:require_complete": True, "params:issue_time": None})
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
            self.assertFalse((restored / "models").exists())
            self.assertFalse((restored / "training_rows").exists())
            self.assertFalse((restored / "features.parquet").exists())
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
            ForecastsWithActuals.validate(scored)
            from forecasts.backtest.fit_dataset import FitBundleDataset
            bundle = FitBundleDataset(original).load()
            with self.assertRaisesRegex(ValueError, "2876 missing quarters"):
                score_forecasts(ForecastsWithActuals.validate(scored.head(96)), bundle, c)
            missing_target = scored.with_columns(
                pl.when(pl.int_range(pl.len()) == 0).then(None).otherwise(pl.col("target")).alias("target"),
                (pl.int_range(pl.len()) == 0).cast(pl.Int64).alias("target_missing"))
            with self.assertRaisesRegex(ValueError, "Missing realised scoring target for 1 quarter"):
                score_forecasts(ForecastsWithActuals.validate(missing_target), bundle, c)
            crossed = scored.with_columns((pl.col("prices_raw_q0.25") + 1).alias("prices_raw_q0.025"))
            crossed_report = score_forecasts(ForecastsWithActuals.validate(crossed), bundle, c)
            self.assertEqual(crossed_report["raw_crossing_rows"], {"prices": len(scored)})
            self.assertEqual(crossed_report["raw_crossing_fraction"], {"prices": 1.})
            rows = Predictions.validate(scored.drop("target", "target_missing"))
            incomplete_truth = r.price_snapshot.filter(pl.col("valid_utc") != rows["delivery_utc"][-1])
            with self.assertRaisesRegex(ValueError, "Realised SMARD prices.*1 missing quarter"):
                join_price_actuals(rows, PriceVersions.validate(incomplete_truth), c, bundle)
            fallback = Predictions.validate(rows.with_columns(pl.lit("seasonal-reference").alias("selected_model")))
            with self.assertRaisesRegex(ValueError, "rejects a fallback on 2026-03-01"):
                join_price_actuals(fallback, r.price_snapshot, c, bundle)
            missing_input = Predictions.validate(rows.with_columns(
                pl.when(pl.int_range(0, pl.len()) == 0).then(1).otherwise(pl.col("price_lag_1_missing"))
                .alias("price_lag_1_missing")
            ))
            with self.assertRaisesRegex(ValueError, "missing input price_lag_1 on 2026-03-01"):
                join_price_actuals(missing_input, r.price_snapshot, c, bundle)
            with self.assertRaises(SchemaError):
                ForecastsWithActuals.validate(scored.with_columns(pl.lit(1).cast(pl.Int64).alias('target_missing')))
            with self.assertRaises(SchemaError):
                ForecastsWithActuals.validate(scored.with_columns(pl.lit(float('inf')).alias('prices_q0.5')))
            with self.assertRaises(SchemaError):
                ForecastsWithActuals.validate(scored.with_columns((pl.col('prices_q0.975') + 1).alias('prices_q0.025')))

    def test_prediction_requires_complete_prices_and_the_selected_model(self) -> None:
        c = config()
        day = date(2026, 3, 29)
        records = history()
        rows = build_day_ahead_price_features(reader(records), (historical_feature_request(day, True),))
        class Model:
            def predict(self, data: FloatArray) -> FloatArray:
                return np.tile([2., -2., 0., -1., 1.], (len(data), 1))
        reference: Reference = dict(medians={q: -5. for q in range(96)}, offsets=[-2, -1, 0, 1, 2],
                                    calibration_rows=96, excluded_rows=0)
        models: dict[str, Predictor] = {name: Model() for name in FEATURES}
        forecast = predict_day(rows, models, reference, c)
        self.assertEqual(forecast.selected_model, "catboost-price-lags")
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

if __name__ == '__main__':
    unittest.main()


def test_pinned_forecast_and_scores_use_only_the_requested_delivery_days(tmp_path: Path) -> None:
    from forecasts.backtest.fit_dataset import FitBundleDataset
    from forecasts.evaluation.pipeline import select_scheduled_model_versions
    from forecasts.evaluation.forecast_pipeline import forecast_day_ahead_prices
    import pytest

    settings = replace(config(), evaluation_start=date(2026, 4, 28), end_exclusive=date(2026, 5, 5))
    prices = reader(history(settings.history_start, settings.end_exclusive))
    report = evaluate(prices, settings, tmp_path)
    assert report["folds"][0]["first_delivery_day"] == "2026-04-01"
    assert report["folds"][0]["evaluation_start"] == "2026-04-28"
    bundle = FitBundleDataset(tmp_path).load()
    features = pl.read_parquet(tmp_path / "features.parquet")
    original = pl.read_parquet(tmp_path / "evaluation_predictions.parquet")
    for start, end in [(date(2026, 4, 30), date(2026, 5, 2)), (date(2026, 5, 2), date(2026, 5, 3))]:
        request = replace(settings, evaluation_start=start, end_exclusive=end)
        selected = select_scheduled_model_versions(bundle, request)
        forecasts = execute(forecast_day_ahead_prices(), **{
            "backtest.day_ahead_features": features, "scheduled_model_versions": selected, "forecast_run_config": request})
        assert isinstance(forecasts, pl.DataFrame)
        expected = original.filter((pl.col("delivery_date") >= start) & (pl.col("delivery_date") < end))
        assert_frame_equal(forecasts, expected, check_exact=True)
        scored = join_price_actuals(Predictions.validate(forecasts), prices.price_snapshot, request, selected)
        result = score_forecasts(scored, selected, request)
        assert result["scored_rows"] == expected.height
        assert [f["first_delivery_day"] for f in result["folds"]] == sorted(set(expected["fold"].dt.to_string()))
        assert result["folds"][0]["evaluation_start"] == start.isoformat()
        assert result["folds"][-1]["end_exclusive"] == end.isoformat()

    for outside in [replace(settings, evaluation_start=date(2026, 4, 27)),
                    replace(settings, end_exclusive=date(2026, 5, 6))]:
        with pytest.raises(ValueError, match="published model coverage"):
            select_scheduled_model_versions(bundle, outside)
