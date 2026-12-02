"""The presentation must preserve evidence, including awkward clock and truth cases."""
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

from forecasts.execution.review import publish
from forecasts.execution.tracking import tracking_client
from forecasts.web import explain
from forecasts.inputs.input_types import Report, Row
from forecasts.market import quarters

from forecasts.web.explain import build_payload, digest, export, HISTORICAL_METHODS, METHODS, QUANTILES, scores


class SourceManifestTest(unittest.TestCase):
    def test_reviewed_sources_match_the_checkout(self) -> None:
        explain._sources()

    def test_changed_wiki_requires_narrative_review(self) -> None:
        actual_digest = explain.digest
        def changed(path: Path) -> str:
            return 'changed' if path.name == 'germany-luxembourg.md' else actual_digest(path)
        with patch.object(explain, 'digest', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'review narrative'):
                explain._sources()


class ExplainTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run_dir = Path(self.tmp.name) / 'run'
        self.run_dir.mkdir()
        self.rows: list[Row] = []
        for day in ('2026-03-29', '2026-10-25'):
            start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo('Europe/Berlin'))
            stop = (start + timedelta(days=1)).astimezone(ZoneInfo('UTC'))
            current = start.astimezone(ZoneInfo('UTC'))
            while current < stop:
                row: Row = {'delivery_utc': current, 'delivery_date': date.fromisoformat(day),
                       'fold': date.fromisoformat(day).replace(day=1), 'target': None if day.startswith('2026-10') else -5.,
                       'selected_model': 'weather', 'fallback_reason': 'demand:demand_source_unavailable',
                       'demand_selected_update_utc': None, 'demand_missing': 1}
                for name in HISTORICAL_METHODS:
                    row.update({f'{name}_q{q}': value for q, value in zip(QUANTILES, (-10., -6., -4., 0., 3.))})
                self.rows.append(row)
                current += timedelta(minutes=15)
        pq.write_table(pa.Table.from_pylist(self.rows), self.run_dir / 'predictions.parquet')
        config = {'quantiles': list(QUANTILES), 'snapshot_id': 'test', 'train_start': '2025-10-15',
                  'evaluation_start': '2026-03-01', 'end_exclusive': '2026-11-01', 'catboost': {}, 'bootstrap': {'block_days': 3, 'samples': 30, 'seed': 1}, 'features': {'prices': ['lag']}}
        (self.run_dir / 'config.json').write_text(json.dumps(config))
        report: Report = {'metrics': scores(self.rows, HISTORICAL_METHODS), 'comparison': {}, 'delivery_rows': 192, 'scored_rows': 92,
                  'missing_truth': 100, 'breakdowns': {'month': {}}, 'folds': [], 'timing_limits': {},
                  'limitations': [], 'raw_crossing_fraction': {}, 'prediction_failures': [], 'fallback_rows': {'weather':192}}
        for month in ('2026-03', '2026-10'):
            selected = [r for r in self.rows if r['delivery_date'].strftime('%Y-%m') == month]
            report['breakdowns']['month'][month] = {'metrics': scores(selected, HISTORICAL_METHODS)}
            report['folds'].append({'first_delivery_day': month + '-01'})
        (self.run_dir / 'report.json').write_text(json.dumps(report))
        self.manifest: Report = {'config': config, 'run_id': 'test', 'code_revision': 'test', 'exploratory': True,
                                 'mlflow_run_id': 'test', 'metaflow_run_id': 'test'}
        self.sign()
        self.review_reader = patch.object(explain, 'read_review', return_value={'evidence_status': None})
        self.review_reader.start()
        self.addCleanup(self.review_reader.stop)
        sources = patch.object(explain, '_sources', return_value={})
        sources.start()
        self.addCleanup(sources.stop)

    def sign(self) -> None:
        self.manifest['artifacts'] = {name: digest(self.run_dir / name) for name in
                                     ('predictions.parquet', 'report.json', 'config.json')}
        (self.run_dir / 'manifest.json').write_text(json.dumps(self.manifest))

    def test_dst_missing_truth_and_negative_prices_survive(self) -> None:
        payload = build_payload(self.run_dir)
        self.assertIsNone(payload['model_method'])
        self.assertEqual(payload['config']['bootstrap']['block_days'], 3)
        spring, autumn = payload['days']
        self.assertEqual([len(spring['points']), len(autumn['points'])], [92, 100])
        self.assertEqual(spring['points'][0]['actual'], -5)
        self.assertEqual(autumn['metrics']['system'], {'rows': 0})
        clocks = [p['clock'] for p in autumn['points']]
        self.assertIn('02:00 CEST', clocks)
        self.assertIn('02:00 CET', clocks)
        self.assertEqual(spring['issue'], '2026-03-28T11:00:00+01:00')
        self.assertEqual(autumn['issue'], '2026-10-24T11:00:00+02:00')
        self.assertEqual(spring['metrics']['system']['median_mae'], 1.)
        self.assertEqual(spring['metrics']['system']['coverage_95'], 1.)

    def test_export_contains_only_browser_assets_and_hashes_them(self) -> None:
        output = Path(self.tmp.name) / 'export'
        self.assertEqual(export(self.run_dir, output), output / 'index.html')
        files = {p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
        self.assertEqual(files, set(explain.PRESENTATION) | {'data.js', 'graph-data.js'})
        data = (output / 'data.js').read_text().removeprefix('window.FORECAST = ').removesuffix(';\n')
        self.assertEqual(json.loads(data)['presentation_sha256'],
                         {name: digest(output / name) for name in files - {'data.js'}})
        self.assertIn('exploratory run', (output / 'graph-data.js').read_text())

    def test_corruption_and_inconsistent_report_fail_before_export(self) -> None:
        output = Path(self.tmp.name) / 'export'
        path = self.run_dir / 'report.json'
        report = json.loads(path.read_text())
        report['metrics']['system']['wis'] += 1
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            export(self.run_dir, output)
        self.assertFalse(output.exists())
        self.sign()
        with self.assertRaisesRegex(ValueError, 'Metric mismatch'):
            export(self.run_dir, output)
        self.assertFalse(output.exists())

    def test_unscored_quantiles_still_require_validation(self) -> None:
        self.rows[-1]['system_q0.025'] = float('nan')
        pq.write_table(pa.Table.from_pylist(self.rows), self.run_dir / 'predictions.parquet')
        self.sign()
        with self.assertRaisesRegex(ValueError, 'finite ordered'):
            build_payload(self.run_dir)

    def test_original_parquet_string_timestamps_remain_readable(self) -> None:
        columns = ('delivery_utc', 'delivery_date', 'fold', 'demand_selected_update_utc')
        for row in self.rows:
            for column in columns:
                if row[column] is not None:
                    row[column] = row[column].isoformat()
        pq.write_table(pa.Table.from_pylist(self.rows), self.run_dir / 'predictions.parquet')
        self.sign()
        payload = build_payload(self.run_dir)
        self.assertEqual([day['date'] for day in payload['days']], ['2026-03-29', '2026-10-25'])

    def test_acceptance_requires_review_receipt_for_exact_artifact(self) -> None:
        root = Path(self.tmp.name)
        receipt = root / 'forecasts/reports/evaluation.json'
        receipt.parent.mkdir(parents=True)
        self.manifest['exploratory'] = False
        report = {'model_method': 'prices'}
        reviewed = {'run_id': self.manifest['run_id'], 'evidence_status': 'accepted_baseline',
                    'report_sha256': self.manifest['artifacts']['report.json']}
        with patch.object(explain, 'ROOT', root):
            receipt.write_text(json.dumps(reviewed | {'report_sha256': 'changed'}))
            self.assertEqual(explain._evidence_status(self.manifest, report, {'evidence_status': None}), 'unknown')
            receipt.write_text(json.dumps(reviewed | {'run_id': 'earlier-run'}))
            self.assertEqual(explain._evidence_status(self.manifest, report, {'evidence_status': None}), 'unknown')
            receipt.write_text(json.dumps(reviewed))
            self.assertEqual(explain._evidence_status(self.manifest, report, {'evidence_status': None}), 'accepted_baseline')

    def test_reexport_reads_latest_run_bound_review(self) -> None:
        self.review_reader.stop()
        end = date(2026, 3, 30)
        config = self.manifest['config'] | {'model_method': 'prices', 'evaluation_start': '2026-03-29',
                                            'end_exclusive': end.isoformat()}
        (self.run_dir / 'config.json').write_text(json.dumps(config))
        rows = [r | {'selected_model': 'prices', 'fallback_reason': ''} for r in self.rows[:92]]
        pq.write_table(pa.Table.from_pylist(rows), self.run_dir / 'predictions.parquet')
        report = json.loads((self.run_dir / 'report.json').read_text())
        metrics = scores(rows, METHODS)
        report.update(model_method='prices', delivery_rows=92, scored_rows=92, missing_truth=0,
                      metrics=metrics, breakdowns={'month': {'2026-03': {'metrics': metrics}}})
        (self.run_dir / 'report.json').write_text(json.dumps(report))
        root = Path(self.tmp.name)
        receipt = root / 'forecasts/reports/evaluation.json'
        receipt.parent.mkdir(parents=True)
        with patch.dict(os.environ, FORECAST_DATA_ROOT=str(root)), patch.object(explain, 'ROOT', root):
            client = tracking_client()
            experiment = client.create_experiment('review', artifact_location=(root / 'artifacts').as_uri())
            tracked = client.create_run(experiment, tags={'forecast_run': self.manifest['run_id']})
            self.manifest.update(config=config, mlflow_run_id=tracked.info.run_id, exploratory=False)
            self.sign()
            receipt.write_text(json.dumps({'run_id': self.manifest['run_id'], 'evidence_status': 'accepted_baseline',
                                           'report_sha256': self.manifest['artifacts']['report.json']}))
            self.assertEqual(build_payload(self.run_dir)['evidence_status'], 'accepted_baseline')
            publish(tracked.info.run_id, {'evidence_status': 'invalid', 'result': 'Incomplete inputs',
                                          'limitations': 'Missing history', 'decision': 'Rerun'},
                    'research/updated-review.json')
            new_export = export(self.run_dir, root / 'updated')
            payload = json.loads((new_export.parent / 'data.js').read_text().removeprefix('window.FORECAST = ').removesuffix(';\n'))
            self.assertEqual(payload['evidence_status'], 'invalid')
            self.assertEqual(payload['review']['decision'], 'Rerun')
            self.assertEqual(payload['review']['artifact_path'], 'research/updated-review.json')
            client.set_tag(tracked.info.run_id, 'forecast_run', 'different')
            with self.assertRaisesRegex(ValueError, 'differs from the saved forecast'):
                build_payload(self.run_dir)

    def test_prices_only_export_checks_complete_delivery_grid_and_actuals(self) -> None:
        start, end = date(2026, 3, 1), date(2026, 4, 1)
        config = self.manifest['config'] | {'model_method': 'prices', 'end_exclusive': end.isoformat()}
        self.manifest['config'] = config
        (self.run_dir / 'config.json').write_text(json.dumps(config))
        rows = []
        for delivery in quarters(start, end):
            row: Row = {'delivery_utc': delivery, 'delivery_date': delivery.astimezone(explain.BERLIN).date(),
                        'fold': start, 'target': -5., 'selected_model': 'prices', 'fallback_reason': ''}
            for name in METHODS:
                row.update({f'{name}_q{q}': value for q, value in zip(QUANTILES, (-10., -6., -4., 0., 3.))})
            rows.append(row)
        report = json.loads((self.run_dir / 'report.json').read_text())
        both = scores(rows, METHODS)
        report.update(model_method='prices', metrics=both, delivery_rows=len(rows), scored_rows=len(rows),
                      missing_truth=0, breakdowns={'month': {'2026-03': {'metrics': both}}})
        (self.run_dir / 'report.json').write_text(json.dumps(report))

        pq.write_table(pa.Table.from_pylist(rows), self.run_dir / 'predictions.parquet')
        self.sign()
        payload = build_payload(self.run_dir)
        self.assertEqual(payload['model_method'], 'prices')
        spring = next(day for day in payload['days'] if day['date'] == '2026-03-29')
        self.assertEqual(len(spring['points']), 92)
        self.assertEqual(set(spring['points'][0]['q']), {'prices', 'reference'})
        self.assertNotIn('demand_update', spring['points'][0])

        pq.write_table(pa.Table.from_pylist(rows[:-1]), self.run_dir / 'predictions.parquet')
        self.sign()
        with self.assertRaisesRegex(ValueError, 'Export delivery grid'):
            build_payload(self.run_dir)

        rows[-1]['target'] = None
        pq.write_table(pa.Table.from_pylist(rows), self.run_dir / 'predictions.parquet')
        self.sign()
        with self.assertRaisesRegex(ValueError, 'requires all realised prices'):
            build_payload(self.run_dir)
