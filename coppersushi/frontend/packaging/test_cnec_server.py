"""The standalone shell preserves routing without initializing the analysis stack."""
from typing import Any, Never
from io import BytesIO
from email.message import Message

from pytest import MonkeyPatch
import subprocess
import sys
import pytest
from coppersushi.frontend.packaging.preview import server


class ResponseBytes(BytesIO):
    headers: dict[str, str]



def test_shell_import_does_not_initialize_dash_or_pandas() -> None:
    subprocess.run([sys.executable, '-c',
        "import sys; from coppersushi.frontend.packaging import preview as cnec_server; assert not {'dash','pandas','plotly'} & sys.modules.keys()"], check=True)

def test_dates_before_publication_history_redirect_without_credentials() -> None:
    response = server.test_client().get('/cnec/2025-11-04')
    assert response.status_code == 302
    assert response.headers['Location'] == '/cnec'

def test_unprepared_local_manifest_is_an_explicit_miss() -> None:
    response = server.test_client().get('/data/cnec/v3/2099-01-01/manifest.json')
    assert response.status_code == 404

def test_opf_does_not_auto_execute_the_standalone_frontend(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("MAPBOX_TOKEN", "test-public-token")
    from coppersushi.frontend.packaging import preview as app
    page = app.server.test_client().get('/opf-2024').get_data(as_text=True)
    assert 'cnec-app.js' not in page
    assert 'plotly-mapbox-3.7.0.min.js' in page

def test_static_shell_needs_no_server_and_safely_embeds_configuration() -> None:
    import json
    from coppersushi.frontend.packaging.shell import render_shell
    token = '</script><script>unsafe</script>'
    html = render_shell(token)
    assert token not in html
    config = html.split('type="application/json">', 1)[1].split('</script>', 1)[0]
    assert json.loads(config) == {'min_day': '2025-11-05', 'token': token}
    subprocess.run([sys.executable, '-c',
        "import sys; from coppersushi.frontend.packaging.shell import render_shell; render_shell('test'); "
        "assert not {'flask','dash','pandas','plotly'} & sys.modules.keys()"], check=True)


@pytest.mark.parametrize('path,embed', [
    ('/', False), ('/cnec', False), ('/cnec/2025-11-05', False),
    ('/embed/cnec', True), ('/embed/cnec/2025-11-05', True),
])
def test_home_and_embed_share_the_shell_with_explicit_header_mode(path: str, embed: bool, monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv('MAPBOX_TOKEN', 'test-public-token')
    from coppersushi.frontend.packaging import preview as app
    for app_server in (server, app.server):
        response = app_server.test_client().get(path)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert f'data-embed="{str(embed).lower()}"' in html
        assert '/assets/cnec-app.js' in html
        navigation = html.split('<nav class="app-navigation">', 1)[1].split('</nav>', 1)[0]
        assert navigation.index('Critical Elements') < navigation.index('Power Flow')


def test_unsupported_embed_date_stays_in_the_embed() -> None:
    response = server.test_client().get('/embed/cnec/2025-11-04')
    assert response.status_code == 302
    assert response.headers['Location'] == '/embed/cnec'


@pytest.mark.parametrize('path', ['/data/cnec/v3/2026-11-09/manifest.json', '/data/opf/v2/opf-2024/manifest.json'])
def test_production_preview_proxies_data_but_keeps_local_assets(monkeypatch: MonkeyPatch, path: str) -> None:
    from coppersushi.frontend.packaging import preview as cnec_server
    calls = []

    def public_file(url: str, *, timeout: int) -> ResponseBytes:
        calls.append((url, timeout))
        from gzip import compress
        response = ResponseBytes(compress(b'{"day":"2026-11-09"}'))
        response.headers = {'Content-Encoding': 'gzip'}
        return response

    monkeypatch.setattr(cnec_server, 'urlopen', public_file)
    client = cnec_server.create_app(production_data=True).test_client()
    response = client.get(path)
    assert response.json == {'day': '2026-11-09'}
    assert calls == [('https://coppersushi.121gigawatts.org' + path, 20)]
    assert client.get('/assets/cnec-app.css').status_code == 200
    assert len(calls) == 1


@pytest.mark.parametrize('status', [403, 404, 503])
def test_production_preview_preserves_missing_and_failed_publications(monkeypatch: MonkeyPatch, status: int) -> None:
    from urllib.error import HTTPError
    from coppersushi.frontend.packaging import preview as cnec_server

    def missing(url: str, *, timeout: int) -> Never:
        raise HTTPError(url, status, 'Unavailable', Message(), None)

    monkeypatch.setattr(cnec_server, 'urlopen', missing)
    client = cnec_server.create_app(production_data=True).test_client()
    assert client.get('/data/cnec/v3/2026-11-10/manifest.json').status_code == status


def test_production_preview_recovers_from_connection_reset(monkeypatch: MonkeyPatch) -> None:
    from coppersushi.frontend.packaging import preview as cnec_server
    attempts = 0

    def flaky(url: str, *, timeout: int) -> ResponseBytes:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionResetError('edge reset')
        response = ResponseBytes(b'{}')
        response.headers = {}
        return response

    monkeypatch.setattr(cnec_server, 'urlopen', flaky)
    client = cnec_server.create_app(production_data=True).test_client()
    assert client.get('/data/cnec/v3/2026-11-09/manifest.json').json == {}
    assert attempts == 2


@pytest.mark.parametrize('path,embed', [('/opf-2024', False), ('/embed/opf-2024', True)])
def test_opf_shell_uses_shared_static_navigation(path: str, embed: bool, monkeypatch: MonkeyPatch) -> None:
    from coppersushi.frontend.packaging import preview as app
    from coppersushi.frontend.packaging.shell import navigation_html
    monkeypatch.setenv('MAPBOX_TOKEN', 'test-public-token')
    page = app.server.test_client().get(path).get_data(as_text=True)
    assert navigation_html() in page
    assert f'data-embed="{str(embed).lower()}"' in page
    assert '/assets/navigation.css' in page
    assert '/assets/opf-app.js' in page


def test_explicit_opf_directory_overrides_production_mode(monkeypatch: MonkeyPatch) -> None:
    from coppersushi import PRODUCT
    from coppersushi.frontend.packaging import preview
    def unexpected(*args: Any, **kwargs: Any) -> Never:
        raise AssertionError('Local candidate preview must not fetch production')
    monkeypatch.setattr(preview, 'urlopen', unexpected)
    app = preview.create_app(production_data=True)
    app.config['OPF_PREVIEW_DIRECTORY'] = PRODUCT / 'frontend/packaging/testdata/opf-embed'
    response = app.test_client().get('/data/opf/v2/opf-2024/snapshots.csv')
    assert response.status_code == 200
    assert b'snapshot' in response.data
