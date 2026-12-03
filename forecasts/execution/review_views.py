"""Install versioned MLflow review views and print the forecast review entry link."""
import argparse
import base64
import importlib.metadata
import json
import os
from pathlib import Path
import time
import zlib

from forecasts.execution.tracking import retained_run, tracking_client


def install(run_id: str, base_url: str) -> None:
    """Install comparison/history views for an explicitly selected execution."""
    config = json.loads(Path(__file__).with_name('review-views.json').read_text())
    if importlib.metadata.version('mlflow') != config['mlflow_version']:
        raise ValueError('Verify the saved-view format with the installed MLflow version first')
    client = tracking_client()
    execution = retained_run(client, run_id)
    if execution.data.tags.get('record_type') != 'execution':
        raise ValueError('Choose a forecast execution run, not a comparison child')
    experiment = client.get_experiment(execution.info.experiment_id)
    config['views']['run-review']['state']['searchFilter'] = (
        f"tags.`mlflow.parentRunId` = '{execution.info.run_id}'")
    links = {}
    for key, view in config['views'].items():
        view_id = f'forecast-{key}'
        if key == 'run-review':
            view_id += f'-{execution.info.run_id}'
        tag = f'mlflow.sharedViewState.{view_id}'
        old = json.loads(experiment.tags.get(tag, '{}'))
        now = int(time.time() * 1000)
        state = 'deflate;' + base64.b64encode(zlib.compress(json.dumps(view['state']).encode())).decode()
        client.set_experiment_tag(experiment.experiment_id, tag, json.dumps({
            'name': view['name'], 'createdAt': old.get('createdAt', now),
            'updatedAt': now, 'state': state}))
        links[key] = f'{base_url.rstrip("/")}/#/experiments/{experiment.experiment_id}/runs?viewStateShareKey={view_id}'
    print('Forecast review: ' + links[config['default_view']])
    for key, url in links.items():
        if key != config['default_view']:
            print(config['views'][key]['name'] + ': ' + url)


def main() -> None:
    """Install forecast review views from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', help='Base URL of the MLflow web UI')
    parser.add_argument('--run', required=True, help='MLflow execution run to review')
    args = parser.parse_args()
    if args.url is None and os.environ.get('FORECAST_MLFLOW_APP'):
        parser.error('--url is required for the managed MLflow web UI')
    install(args.run, args.url or 'http://127.0.0.1:5001')


if __name__ == '__main__':
    main()
