"""Exercise the deployed edge function, including private-path rejection."""
import json
from pathlib import Path
import subprocess

import pytest
from flask.testing import FlaskClient

from coppersushi.frontend.packaging.preview import create_app


@pytest.fixture
def preview(tmp_path: Path) -> FlaskClient:
    app = create_app(production_data=False)
    app.config['SITE_DIRECTORY'] = tmp_path
    return app.test_client()


SOURCE = Path('coppersushi/infra/lambda/hostname.tf').read_text().split('code    = <<-JS\n')[1].split('\n  JS')[0]


@pytest.mark.parametrize('path,filename', [
    ('/polish-export-caps', 'polish-cap.html'),
    ('/embed/polish-export-caps/breakdown', 'polish-cap-breakdown.html'),
    ('/embed/polish-export-caps/intervals/', 'polish-cap-intervals.html'),
    ('/', 'index.html'), ('/cnec/2026-11-10', 'index.html'),
    ('/embed/cnec/2026-11-10', 'embed.html'), ('/opf-2024', 'opf.html'),
    ('/cnec/2026-11-10/', 'index.html'), ('/embed/cnec/2026-11-10/', 'embed.html'),
    ('/opf-2024/', 'opf.html'), ('/embed/opf-2024/', 'opf-embed.html'), ('/assets/opf-app.js', 'assets/opf-app.js'),
])
def test_static_shell_routes(path: str, filename: str, preview: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    if filename.endswith('.html'):
        monkeypatch.setenv('MAPBOX_TOKEN', 'test-public-token')
        response = preview.get(path)
        assert response.status_code == 200
        assert f'data-embed="{str(path.startswith("/embed/")).lower()}"' in response.get_data(as_text=True)
    event = json.dumps({'request': {'uri': path}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result)['uri'] == f'/data/cnec/v1/ui/{filename}'


@pytest.mark.parametrize('path', [
    '/data', '/data/forecasts/private.json', '/site/forecasts/', '/notes//index.html',
    '/notes/../private.json', '/notes/%2e%2e/private.json', '/notes/a%2Fb.js',
])
def test_reserved_or_invalid_paths_are_rejected(path: str, preview: FlaskClient, tmp_path: Path) -> None:
    event = json.dumps({'request': {'uri': path}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result)['statusCode'] == 404
    for name in ['site/forecasts/index.html', 'data/index.html', 'data/forecasts/private.json',
                 'notes/index.html', 'notes/a/b.js', 'private.json']:
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('must stay hidden')
    assert preview.get(path).status_code == 404


@pytest.mark.parametrize('path,key', [
    ('/forecasts/', 'forecasts/index.html'),
    ('/forecasts/releases/release/app.js', 'forecasts/releases/release/app.js'),
    ('/forecasts/releases/release/graph/viewer.js', 'forecasts/releases/release/graph/viewer.js'),
    ('/cnec/app.js', 'cnec/app.js'),
    ('/embed/cnec/notes/', 'embed/cnec/notes/index.html'),
    ('/notes/method', 'notes/method/index.html'),
    ('/notes/method/', 'notes/method/index.html'),
    ('/notes/method/plot.js', 'notes/method/plot.js'),
    ('/another-page/', 'another-page/index.html'),
    ('/cache/v1/private', 'cache/v1/private/index.html'),
    ('/ui-rollback/release/index.html', 'ui-rollback/release/index.html'),
    ('/candidates/private', 'candidates/private/index.html'),
])
def test_site_routes_stay_inside_site_prefix(path: str, key: str, preview: FlaskClient, tmp_path: Path) -> None:
    file = tmp_path / key
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(key)
    assert preview.get(path + '?day=2026-11-10').get_data(as_text=True) == key
    event = json.dumps({'request': {'uri': path, 'querystring': {'day': {'value': '2026-11-10'}}}})
    result = subprocess.check_output(['node', '-e', SOURCE + f'\nconsole.log(JSON.stringify(handler({event})));'], text=True)
    assert json.loads(result) == {
        'uri': f'/site/{key}', 'querystring': {'day': {'value': '2026-11-10'}},
    }


def test_forecast_entry_redirects_for_relative_assets(preview: FlaskClient) -> None:
    response = preview.get('/forecasts')
    assert response.status_code == 302
    assert response.location == '/forecasts/'
    result = subprocess.check_output(['node', '-e', SOURCE + "\nconsole.log(JSON.stringify(handler({request:{uri:'/forecasts'}})));"], text=True)
    assert json.loads(result)['headers']['location']['value'] == '/forecasts/'


def test_forecast_edition_sources(tmp_path: Path) -> None:
    from unittest.mock import patch
    from flask import Response

    app = create_app(production_data=True)
    client = app.test_client()
    prefix = '/data/forecasts/editions/'
    with patch('coppersushi.frontend.packaging.preview.production_file', return_value=Response('public')) as fetch:
        for name in ['private.json', '2026-02-30.json', 'runs/2026-12-09.json']:
            assert client.get(prefix + name).status_code == 404
        fetch.assert_not_called()
        for name in ['schedule.json', '2026-12-09.json']:
            assert client.get(prefix + name).data == b'public'
            fetch.assert_called_with('forecasts/editions/' + name)
        app.config['FORECAST_EDITIONS_DIRECTORY'] = tmp_path
        (tmp_path / 'schedule.json').write_text('local')
        assert client.get(prefix + 'schedule.json').data == b'local'
        assert client.get(prefix + '2026-12-09.json').status_code == 404
        assert fetch.call_count == 2
