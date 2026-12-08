"""Exercise the deployed edge function, including private-path rejection."""
import json
from pathlib import Path
import subprocess

import pytest

SOURCE = Path('coppersushi/infra/lambda/hostname.tf').read_text().split('code    = <<-JS\n')[1].split('\n  JS')[0]


@pytest.mark.parametrize('path,filename', [
    ('/polish-export-caps', 'polish-cap.html'),
    ('/embed/polish-export-caps/breakdown', 'polish-cap-breakdown.html'),
    ('/embed/polish-export-caps/intervals/', 'polish-cap-intervals.html'),
    ('/', 'index.html'), ('/cnec/2026-11-10', 'index.html'),
    ('/embed/cnec/2026-11-10', 'embed.html'), ('/opf-2024', 'opf.html'),
    ('/embed/opf-2024/', 'opf-embed.html'), ('/assets/opf-app.js', 'assets/opf-app.js'),
])
def test_static_shell_routes(path: str, filename: str) -> None:
    event = json.dumps({'request': {'uri': path}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result)['uri'] == f'/data/cnec/v1/ui/{filename}'


@pytest.mark.parametrize('path', ['/cache/v1/private', '/ui-rollback/release/index.html', '/_dash-update-component', '/missing', '/candidates/private'])
def test_unknown_routes_cannot_reach_private_s3_objects(path: str) -> None:
    event = json.dumps({'request': {'uri': path}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result)['statusCode'] == 404


@pytest.mark.parametrize('path,key', [
    ('/forecasts/', 'index.html'),
    ('/forecasts/app.js', 'app.js'),
    ('/forecasts/theme/article.css', 'theme/article.css'),
    ('/forecasts/graph/viewer.js', 'graph/viewer.js'),
])
def test_forecast_site_routes(path: str, key: str) -> None:
    event = json.dumps({'request': {'uri': path}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result)['uri'] == f'/data/forecasts/site/{key}'


def test_forecast_entry_redirects_for_relative_assets() -> None:
    result = subprocess.check_output(['node', '-e', SOURCE + "\nconsole.log(JSON.stringify(handler({request:{uri:'/forecasts'}})));"], text=True)
    assert json.loads(result)['headers']['location']['value'] == '/forecasts/'
