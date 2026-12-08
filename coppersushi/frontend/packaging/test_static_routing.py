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


@pytest.mark.parametrize('path', [
    '/data', '/data/forecasts/private.json', '/site/forecasts/', '/notes//index.html',
    '/notes/../private.json', '/notes/%2e%2e/private.json', '/notes/a%2Fb.js',
])
def test_reserved_or_invalid_paths_are_rejected(path: str) -> None:
    event = json.dumps({'request': {'uri': path}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result)['statusCode'] == 404


@pytest.mark.parametrize('path,key', [
    ('/forecasts/', 'forecasts/index.html'),
    ('/forecasts/releases/release/app.js', 'forecasts/releases/release/app.js'),
    ('/forecasts/releases/release/graph/viewer.js', 'forecasts/releases/release/graph/viewer.js'),
    ('/notes/method', 'notes/method/index.html'),
    ('/notes/method/', 'notes/method/index.html'),
    ('/notes/method/plot.js', 'notes/method/plot.js'),
    ('/another-page/', 'another-page/index.html'),
    ('/cache/v1/private', 'cache/v1/private/index.html'),
    ('/ui-rollback/release/index.html', 'ui-rollback/release/index.html'),
    ('/candidates/private', 'candidates/private/index.html'),
])
def test_site_routes_stay_inside_site_prefix(path: str, key: str) -> None:
    event = json.dumps({'request': {'uri': path, 'querystring': {'day': {'value': '2026-11-10'}}}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result) == {
        'uri': f'/site/{key}', 'querystring': {'day': {'value': '2026-11-10'}},
    }


def test_forecast_entry_redirects_for_relative_assets() -> None:
    result = subprocess.check_output(['node', '-e', SOURCE + "\nconsole.log(JSON.stringify(handler({request:{uri:'/forecasts'}})));"], text=True)
    assert json.loads(result)['headers']['location']['value'] == '/forecasts/'
