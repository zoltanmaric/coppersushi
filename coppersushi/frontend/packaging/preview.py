"""Local static-view preview; production serves the same shells and files from S3."""
import argparse
import re

from coppersushi import REPO
from datetime import date
from gzip import decompress
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import urlopen
from flask import Blueprint, Flask, Response, current_app, request, send_from_directory
from coppersushi.pipelines.data_sources import credentials

from coppersushi.pipelines.cnec.support import FIRST_DAY
from coppersushi.frontend.packaging.shell import render_shell
routes = Blueprint('cnec', __name__)

@routes.get('/')
@routes.get('/embed/cnec', strict_slashes=False)
@routes.get('/embed/cnec/<day>', strict_slashes=False)
@routes.get('/cnec', strict_slashes=False)
@routes.get('/cnec/<day>', strict_slashes=False)
def index(day: str | None = None) -> str | Response:
    embed = request.path.startswith('/embed/')
    if day is not None:
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', day):
            return static_page(request.path[1:])
        try:
            if date.fromisoformat(day) < FIRST_DAY:
                return Response(status=302, headers={'Location':'/embed/cnec' if embed else '/cnec'})
        except ValueError:
            pass
    return render_shell(credentials.token('MAPBOX_TOKEN', Path('.secrets/.mapbox_token')), embed=embed)

def production_file(path: str) -> Response:
    url = 'https://coppersushi.121gigawatts.org/data/' + quote(path, safe='/')
    # Full-day prefetch can encounter transient connection resets at the edge.
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20) as response:
                body = response.read()
                if response.headers.get('Content-Encoding') == 'gzip':
                    body = decompress(body)
                return Response(body, content_type='application/json')
        except HTTPError as error:
            if error.code not in (502, 503, 504) or attempt == 2:
                return Response(status=error.code)
        except (URLError, OSError, HTTPException):
            if attempt == 2:
                return Response('Production data is unavailable', status=502)

    return Response('Production data is unavailable', status=502)

@routes.get('/data/forecasts/editions/<filename>')
def forecast_edition(filename: str) -> Response:
    if filename != 'schedule.json':
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}\.json', filename):
            return Response(status=404)
        try:
            date.fromisoformat(filename[:-5])
        except ValueError:
            return Response(status=404)
    directory = current_app.config.get('FORECAST_EDITIONS_DIRECTORY')
    if directory is None and current_app.config['PRODUCTION_DATA']:
        return production_file('forecasts/editions/' + filename)
    return send_from_directory(directory or REPO / 'coppersushi/data/browser/data/forecasts/editions', filename)


@routes.get('/data/cnec/v3/<path:filename>')
def local_data(filename: str) -> Response:
    if current_app.config.get('PRODUCTION_DATA', False):
        return production_file('cnec/v3/' + filename)
    return send_from_directory(REPO / 'coppersushi/data/browser/data/cnec/v3',filename)


@routes.get('/polish-export-caps', strict_slashes=False)
@routes.get('/embed/polish-export-caps/intervals', strict_slashes=False)
@routes.get('/embed/polish-export-caps/breakdown', strict_slashes=False)
def polish_cap_index() -> str:
    return render_shell(credentials.token('MAPBOX_TOKEN', Path('.secrets/.mapbox_token')),
                        embed=request.path.startswith('/embed/'), view='polish-cap-breakdown' if request.path.rstrip('/').endswith('/breakdown') else 'polish-cap')


@routes.get('/data/cnec/studies/polish-export-caps/<path:filename>')
def polish_cap_data(filename: str) -> Response:
    return send_from_directory(REPO / 'coppersushi/data/browser/data/cnec/studies/polish-export-caps', filename)


opf_routes = Blueprint('opf_static', __name__)


@opf_routes.get('/opf-2024', strict_slashes=False)
@opf_routes.get('/embed/opf-2024', strict_slashes=False)
def opf_index() -> str:
    return render_shell(credentials.token('MAPBOX_TOKEN', Path('.secrets/.mapbox_token')),
                        embed=request.path.startswith('/embed/'), view='opf')


@opf_routes.get('/data/opf/v2/opf-2024/<path:filename>')
def opf_data(filename: str) -> Response:
    directory = current_app.config.get('OPF_PREVIEW_DIRECTORY')
    if directory is not None:
        return send_from_directory(directory, filename)
    if current_app.config.get('PRODUCTION_DATA', False):
        return production_file('opf/v2/opf-2024/' + filename)
    return send_from_directory(REPO / 'coppersushi/data/browser/data/opf/v2/opf-2024', filename)


@routes.get('/<path:filename>')
def static_page(filename: str) -> Response:
    """Mirror CloudFront directory lookup within the public site tree."""
    path = request.environ.get('RAW_URI', request.path).split('?', 1)[0]
    if (path != '/' + filename or filename.split('/')[0] in {'data', 'site', 'assets'}
            or not re.fullmatch(r'(/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)+/?', path)):
        return Response(status=404)
    if path == '/forecasts':
        return Response(status=302, headers={'Location': '/forecasts/'})
    if '.' not in filename.rsplit('/', 1)[-1]:
        filename = filename.rstrip('/') + '/index.html'
    return send_from_directory(current_app.config['SITE_DIRECTORY'], filename)


def create_app(*, production_data: bool) -> Flask:
    """Preview local frontend assets against disk files or public production data."""
    app = Flask(__name__, static_folder=str(REPO / 'coppersushi/frontend/dist/assets'), static_url_path='/assets')
    app.config['PRODUCTION_DATA'] = production_data
    app.config['SITE_DIRECTORY'] = REPO / 'coppersushi/data/browser/site'
    app.url_map.merge_slashes = False
    app.register_blueprint(routes)
    app.register_blueprint(opf_routes)
    return app


server = create_app(production_data=False)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--forecast-run', type=Path, help='Build the Observatory from this saved run')
    parser.add_argument('--forecast-editions', type=Path, help='Read public edition files from this local directory')
    args = parser.parse_args()
    app = create_app(production_data=True)
    if args.forecast_editions:
        app.config['FORECAST_EDITIONS_DIRECTORY'] = args.forecast_editions.resolve()
    if args.forecast_run:
        from forecasts.web.publish import stage

        stage(args.forecast_run, app.config['SITE_DIRECTORY'])
    app.run(host='127.0.0.1', port=8050)
