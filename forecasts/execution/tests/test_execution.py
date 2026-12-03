"""Frozen definitions, source isolation and retained reproduction attempts."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from forecasts.execution import run, tracking

CONFIG = Path(__file__).resolve().parents[2] / 'run-config.json'
FLOW = '''import argparse
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument('command')
for name in ('config', 'snapshot', 'output', 'mlflow-run'):
    p.add_argument('--' + name)
a = p.parse_args()
Path(a.output, 'executed.txt').write_text(Path(__file__).with_name('marker.txt').read_text())
'''
REPLAY = '''if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    p = argparse.ArgumentParser()
    p.add_argument('command')
    p.add_argument('--source', type=Path)
    p.add_argument('--destination', type=Path)
    p.add_argument('--snapshot', type=Path)
    a = p.parse_args()
    a.destination.mkdir()
    (a.destination / 'verification.json').write_text(json.dumps({
        'run_id': a.source.name, 'predictions_match': True, 'scores_match': True,
        'module': __spec__.name}))
'''


class ExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / 'repo'
        sources = self.repo / 'forecasts'
        self.execution = sources / 'execution'
        self.execution.mkdir(parents=True)
        (sources / '__init__.py').write_text('')
        (self.execution / '__init__.py').write_text('')
        (self.execution / 'flow.py').write_text(FLOW)
        (self.execution / 'marker.txt').write_text('frozen version')
        (sources / 'run-config.json').write_bytes(CONFIG.read_bytes())
        self.proposal = self.repo / 'coppersushi-wiki/price-forecasting/research/proposal.md'
        self.proposal.parent.mkdir(parents=True)
        self.proposal.write_text('Frozen evaluation proposal')
        self.environment = run._environment()
        (self.execution / 'run.py').write_text(
            f'def _environment():\n    return {self.environment!r}\n\n{REPLAY}')
        (self.repo / 'pyproject.toml').write_text('[project]\nname = "fixture"\n')
        (self.repo / 'pixi.lock').write_text('frozen runtime dependencies\n')
        for args in [('init', '-q'), ('add', 'forecasts', 'pyproject.toml', 'pixi.lock', 'coppersushi-wiki'),
                     ('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'Fixture')]:
            subprocess.run(['git', '-C', str(self.repo), *args], check=True)
        for patcher in (patch.object(run, 'ROOT', self.repo),
                        patch.dict(os.environ, FORECAST_DATA_ROOT=str(self.root / 'data'))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_accepted_run_requires_a_proposal(self) -> None:
        with self.assertRaisesRegex(ValueError, "research proposal"):
            run.prepare(self.repo / 'forecasts/run-config.json')

    def test_preparation_freezes_definitions_without_using_launcher_packages(self) -> None:
        with patch.object(run, '_environment', side_effect=AssertionError('launcher is not the runtime')):
            directory, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        manifest = json.loads((directory / 'manifest.json').read_text())
        self.assertNotIn('environment', manifest)
        for name, field in [('pixi.lock', 'lock_sha256'), ('pyproject.toml', 'project_sha256')]:
            self.assertEqual(run.digest(directory / name), manifest[field])
        with tarfile.open(directory / 'code.tar') as archive:
            self.assertIn('pixi.lock', archive.getnames())
            self.assertIn('pyproject.toml', archive.getnames())
        (self.repo / 'pixi.lock').write_text('uncommitted change')
        with self.assertRaisesRegex(ValueError, 'committed code'):
            run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)

    def test_prepared_execution_ignores_later_source_and_lock_edits(self) -> None:
        directory, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        self.proposal.write_text('edited proposal')
        (self.execution / 'marker.txt').write_text('edited checkout')
        (self.execution / 'flow.py').write_text('raise AssertionError("mutable checkout executed")\n')
        (self.repo / 'pixi.lock').write_text('different dependencies')
        # Substitute installation only; run the archived flow in a real subprocess.
        with patch.object(run, '_restore_runtime', return_value=[sys.executable]):
            run.run_flow(directory, self.root / 'snapshot')
        self.assertEqual((directory / 'executed.txt').read_text(), 'frozen version')
        manifest = json.loads((directory / 'manifest.json').read_text())
        self.assertEqual(manifest['environment'], self.environment)
        self.assertEqual(manifest['proposal']['wiki_path'], self.proposal.relative_to(self.repo).as_posix())
        self.assertEqual(manifest['proposal']['git_revision'], manifest['code_revision'])
        self.assertEqual(manifest['proposal']['sha256'], run.digest(directory / 'proposal.md'))
        client = tracking.tracking_client()
        experiment = client.get_experiment_by_name('germany-luxembourg-local')
        assert experiment is not None
        tracked = client.search_runs([experiment.experiment_id])[0]
        self.assertEqual(tracked.info.status, 'FINISHED')
        frozen_proposal = Path(client.download_artifacts(tracked.info.run_id, 'research/proposal.md'))
        self.assertEqual(frozen_proposal.read_text(), 'Frozen evaluation proposal')
        self.assertEqual((self.execution / 'marker.txt').read_text(), 'edited checkout')

    def test_failed_shared_run_retains_outputs_and_archival_status(self) -> None:
        (self.execution / 'flow.py').write_text(FLOW.replace(
            'a = p.parse_args()', """p.add_argument('--run-id-file')
a = p.parse_args()
import os
Path(a.run_id_file).write_text('123')
if os.environ.get('FIXTURE_RETAIN_WORKFLOW') == 'true':
    task = Path(os.environ['METAFLOW_DATASTORE_SYSROOT_LOCAL'], '.metaflow',
                'ForecastEvaluation', '123', 'backtest', '1')
    task.mkdir(parents=True)
    (task / 'stderr.log').write_text('missing verified price labels')
    import gzip, hashlib, json
    datastore = Path(os.environ['METAFLOW_DATASTORE_SYSROOT_LOCAL'])
    config = Path(a.config).read_bytes()
    include = datastore / 'data' / 'ForecastEvaluation' / hashlib.sha1(config).hexdigest()
    include.parent.mkdir(parents=True)
    include.write_bytes(gzip.compress(config))
    objects = datastore / '.metaflow' / 'ForecastEvaluation' / 'data'
    blob = objects / 'ab' / ('ab' * 20)
    blob.parent.mkdir(parents=True)
    blob.write_bytes(gzip.compress(b'IncludeFile descriptor'))
    (task / '0.data.json').write_text(json.dumps({'objects': {'config': blob.name}}))
""") + '\nraise SystemExit(7)\n')
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Test',
                        '-c', 'user.email=test@example.invalid', 'commit', '-qam', 'Failing fixture'], check=True)
        client = tracking.local_tracking_client()
        client.create_experiment('germany-luxembourg', artifact_location=(self.root / 'shared').as_uri())
        for archive in ('false', 'true'):
            with (self.subTest(archive=archive),
                  patch.object(run, '_restore_runtime', return_value=[sys.executable]),
                  patch.object(tracking, 'tracking_client', return_value=client),
                  patch.object(run, 'tracking_client', return_value=client),
                  patch.dict(os.environ, FORECAST_MLFLOW_APP='arn:aws:sagemaker:test',
                             FIXTURE_RETAIN_WORKFLOW=archive)):
                directory, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    run.run_flow(directory, self.root / 'snapshot')
                self.assertEqual(error.exception.returncode, 7)
                config = (directory / 'config.json').read_bytes()
                shutil.rmtree(directory)
                if archive == 'true':
                    shutil.rmtree(self.root / 'data/metaflow')
                experiment = client.get_experiment_by_name('germany-luxembourg')
                assert experiment is not None
                tracked, = client.search_runs([experiment.experiment_id],
                                              filter_string=f"tags.forecast_run = '{directory.name}'")
                self.assertEqual(tracked.info.status, 'FAILED')
                self.assertEqual(tracked.data.tags['failure_exit_code'], '7')
                self.assertEqual(tracked.data.tags['run_evidence'], 'retained')
                self.assertEqual(tracked.data.tags['metaflow_run'], 'ForecastEvaluation/123')
                artifacts = Path(client.download_artifacts(tracked.info.run_id, 'run'))
                self.assertEqual((artifacts / 'executed.txt').read_text(), 'frozen version')
                self.assertTrue((artifacts / 'code.tar').is_file())
                if archive == 'true':
                    self.assertEqual(tracked.data.tags['metaflow_evidence'], 'retained')
                    package = client.download_artifacts(tracked.info.run_id, 'metaflow/workflow.tar.gz')
                    with tarfile.open(package) as evidence:
                        stderr = evidence.extractfile('ForecastEvaluation/123/backtest/1/stderr.log')
                        assert stderr is not None
                        self.assertEqual(stderr.read(), b'missing verified price labels')
                        saved_config = evidence.extractfile('ForecastEvaluation/123/parameters/config.json')
                        assert saved_config is not None
                        self.assertEqual(saved_config.read(), config)
                else:
                    self.assertEqual(tracked.data.tags['metaflow_evidence'], 'unavailable: FileNotFoundError')

    def test_reproduce_restores_the_tracked_run_and_enters_the_archived_runtime(self) -> None:
        source, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        for name in ('features.parquet', 'predictions.parquet', 'report.json',
                     'models/2026-01-01/reference.json', 'models/2026-01-01/prices.cbm'):
            output = source / name
            output.parent.mkdir(exist_ok=True, parents=True)
            output.write_text(name)
        manifest = json.loads((source / 'manifest.json').read_text())
        manifest.update(environment=self.environment, artifacts={
            path.relative_to(source).as_posix(): run.digest(path)
            for path in source.rglob('*') if path.is_file() and path.name != 'manifest.json'
        })
        (source / 'manifest.json').write_text(json.dumps(manifest))
        client = tracking.local_tracking_client()
        experiment = client.create_experiment('germany-luxembourg', artifact_location=(self.root / 'shared').as_uri())
        archived = client.create_run(experiment, tags={'record_type': 'execution', 'forecast_run': source.name})
        client.log_artifacts(archived.info.run_id, str(source), artifact_path='run')
        client.set_terminated(archived.info.run_id)
        shutil.rmtree(source)
        with (patch.dict(os.environ, FORECAST_MLFLOW_APP='arn:aws:sagemaker:test'),
              patch.object(run, 'tracking_client', return_value=client),
              patch.object(run, '_restore_runtime', return_value=[sys.executable])):
            destination = run.reproduce(source.name, snapshot=self.root / 'snapshot')
        status = json.loads((destination / 'attempt.json').read_text())
        self.assertEqual(status['status'], 'verified')
        self.assertEqual((source / 'models/2026-01-01/prices.cbm').read_text(), 'models/2026-01-01/prices.cbm')

    def test_pre_pixi_reproduction_uses_the_archived_requirements_and_cli(self) -> None:
        lock = self.repo / 'forecasts/requirements-lock.txt'
        lock.write_text('# Archived dependency lock')
        legacy_replay = REPLAY.replace("    p.add_argument('--snapshot', type=Path)",
                                       "    p.add_argument('--profile')\n    p.add_argument('--bucket')\n    p.add_argument('--region')")
        (self.execution / 'run.py').write_text(f'def environment():\n    return {self.environment!r}\n\n{legacy_replay}')
        subprocess.run(['git', '-C', str(self.repo), 'add', 'forecasts'], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Test',
                        '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'Pre-Pixi fixture'], check=True)
        source, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        manifest = json.loads((source / 'manifest.json').read_text())
        for field in ('environment_manager', 'model_method', 'runtime_environment'):
            manifest.pop(field)
        manifest.update(environment=self.environment, lock_sha256=run.digest(lock),
                        artifacts={'code.tar': run.digest(source / 'code.tar')})
        (source / 'manifest.json').write_text(json.dumps(manifest))
        recorded: list[Path] = []

        def restore(code: Path, frozen: run.Report, env: dict[str, str]) -> list[str]:
            self.assertEqual(frozen['lock_sha256'], run.digest(code / 'forecasts/requirements-lock.txt'))
            recorded.append(code)
            return [sys.executable]

        with (patch.object(run, '_restore_legacy_runtime', side_effect=restore),
              patch.object(run, '_restore_runtime', side_effect=AssertionError('unexpected Pixi installer'))):
            destination = run.reproduce(source.name, 'fixture-profile', 'fixture-bucket')
        self.assertEqual(recorded, [destination / 'code'])
        result = json.loads((destination / 'result/verification.json').read_text())
        self.assertTrue(result['scores_match'])

    def test_changed_frozen_definitions_are_rejected_before_install(self) -> None:
        directory, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        manifest = json.loads((directory / 'manifest.json').read_text())
        code = self.root / 'extracted'
        with tarfile.open(directory / 'code.tar') as archive:
            archive.extractall(code, filter='data')
        (code / 'pixi.lock').write_text('corrupt lock')
        with self.assertRaisesRegex(ValueError, 'pixi.lock'):
            run._restore_runtime(code, manifest, {})

    def test_damaged_model_leaves_failed_reproduction_record(self) -> None:
        source, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        model = source / 'prices.cbm'
        model.write_bytes(b'original')
        manifest = json.loads((source / 'manifest.json').read_text())
        manifest['artifacts'] = {model.name: run.digest(model)}
        (source / 'manifest.json').write_text(json.dumps(manifest))
        model.write_bytes(b'damaged')

        with self.assertRaisesRegex(ValueError, 'checksum mismatch: prices.cbm'):
            run.reproduce(source.name, snapshot=self.root / 'snapshot')
        parent = self.root / 'data/reproductions' / source.name
        record, = parent.glob('*/attempt.json')
        attempt = json.loads(record.read_text())
        self.assertEqual(attempt['source_run_id'], source.name)
        self.assertEqual(attempt['status'], 'failed')

    def test_reproduction_retries_preserve_failed_and_successful_attempts(self) -> None:
        source, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        manifest = json.loads((source / 'manifest.json').read_text())
        manifest.update(environment=self.environment, artifacts={'code.tar': run.digest(source / 'code.tar')})
        (source / 'manifest.json').write_text(json.dumps(manifest))
        calls = []

        def fail_install(args: list[str], **kwargs: object) -> None:
            if 'install' in args:
                raise subprocess.CalledProcessError(1, args)

        def replay(args: list[str], **kwargs: object) -> None:
            if 'replay' in args:
                self.assertIn('forecasts.execution.run', args)
                output = Path(args[args.index('--destination') + 1])
                output.mkdir()
                (output / 'verification.json').write_text(json.dumps({
                    'run_id': source.name, 'predictions_match': True, 'scores_match': True}))
                calls.append(output.parent)
                if len(calls) > 1:
                    self.assertEqual(args[args.index('--snapshot') + 1], str(self.root / 'snapshot'))
                    self.assertNotIn('--profile', args)

        with patch.object(run.subprocess, 'run', side_effect=fail_install):
            with self.assertRaises(subprocess.CalledProcessError):
                run.reproduce(source.name, 'fixture', 'fixture', 'eu-west-1')
        parent = self.root / 'data/reproductions' / source.name
        failed = next(parent.iterdir())
        original = (failed / 'attempt.json').read_bytes()
        self.assertEqual(json.loads(original)['status'], 'failed')
        with patch.object(run.subprocess, 'run', side_effect=replay), \
                patch.object(run, '_probe_environment', return_value=self.environment):
            first = run.reproduce(source.name, 'fixture', 'fixture', 'eu-west-1')
            second = run.reproduce(source.name, snapshot=self.root / 'snapshot')
        self.assertEqual(len({failed, first, second}), 3)
        self.assertEqual((failed / 'attempt.json').read_bytes(), original)
        for attempt in calls:
            self.assertEqual(json.loads((attempt / 'attempt.json').read_text())['status'], 'verified')
            self.assertTrue((attempt / 'result/verification.json').exists())

    def test_probe_and_replay_use_the_runner_in_an_old_archive(self) -> None:
        for name in ('run.py', 'flow.py', 'marker.txt'):
            (self.execution / name).rename(self.execution.parent / name)
        (self.execution / '__init__.py').unlink()
        self.execution.rmdir()
        for args in [('add', 'forecasts'),
                     ('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'Old layout')]:
            subprocess.run(['git', '-C', str(self.repo), *args], check=True)
        source, _ = run.prepare(self.repo / 'forecasts/run-config.json', proposal=self.proposal)
        manifest = json.loads((source / 'manifest.json').read_text())
        manifest.update(environment=self.environment, artifacts={'code.tar': run.digest(source / 'code.tar')})
        (source / 'manifest.json').write_text(json.dumps(manifest))
        with (self.execution.parent / 'run.py').open('a') as script:
            script.write('raise AssertionError("mutable checkout executed")\n')

        with patch.object(run, '_restore_runtime', return_value=[sys.executable]):
            attempt = run.reproduce(source.name, snapshot=self.root / 'snapshot')
        verification = json.loads((attempt / 'result/verification.json').read_text())
        self.assertEqual(verification['module'], 'forecasts.run')
