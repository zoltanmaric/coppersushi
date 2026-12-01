"""Serve the local forecast metadata panel alongside Kedro-Viz."""
from html import escape
from importlib.resources import files
from pathlib import Path
import subprocess
from urllib.parse import quote, urlencode

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from kedro_viz.api.apps import create_api_app_from_project
from kedro_viz.data_access import data_access_manager
from kedro_viz.integrations.kedro.data_loader import load_data
from kedro_viz.models.metadata import NodeExtras
from kedro_viz.server import populate_data
import pyarrow.parquet as pq

from .datasets import PriceTable


def create_app() -> FastAPI:
    project = Path(__file__).resolve().parents[1]
    repo = project.parents[1]
    catalog, pipelines, extras = load_data(project)
    configs, _, _, _ = catalog.to_config()
    for name, config in configs.items():
        if not isinstance(catalog.get(name), PriceTable):
            continue
        path = project / config["filepath"]
        if path.is_file():
            footer = pq.read_metadata(path)
            extra = extras.setdefault(name, NodeExtras())
            extra.stats = {"rows": footer.num_rows, "columns": len(footer.schema.to_arrow_schema()),
                           "file_size": path.stat().st_size}
    populate_data(data_access_manager, catalog, pipelines, extras)

    path = (project / configs["run_settings"]["filepath"]).resolve()
    relative = path.relative_to(repo).as_posix()
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    github = f"https://github.com/zoltanmaric/coppersushi/blob/{revision}/{quote(relative)}"
    ide = "pycharm://open?" + urlencode({"file": str(path)}, quote_via=quote)
    tag = (f'<script defer src="/forecast-panel.js" data-path="{escape(str(path))}" '
           f'data-relative="{escape(relative)}" data-ide="{escape(ide)}" '
           f'data-github="{escape(github)}"></script><link rel="stylesheet" href="/forecast-panel.css">')
    index = files("kedro_viz").joinpath("html", "index.html").read_text().replace("</head>", tag + "</head>")
    app = FastAPI()

    @app.get("/")
    @app.get("/workflow")
    def page() -> HTMLResponse:
        return HTMLResponse(index)

    @app.get("/forecast-panel.js")
    def panel_script() -> FileResponse:
        return FileResponse(Path(__file__).with_name("panel.js"), media_type="text/javascript")

    @app.get("/forecast-panel.css")
    def panel_style() -> FileResponse:
        return FileResponse(Path(__file__).with_name("panel.css"), media_type="text/css")

    app.mount("/", create_api_app_from_project(project))
    return app
