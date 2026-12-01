"""Serve the local forecast metadata panel alongside Kedro-Viz."""
from html import escape
from importlib.resources import files
from inspect import formatannotation, isclass, signature
from pathlib import Path
import re
from typing import get_args, get_type_hints
import subprocess
from urllib.parse import quote, urlencode

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from kedro.pipeline import Node
from kedro_viz.api.apps import create_api_app_from_project
from kedro_viz.data_access import data_access_manager
from kedro_viz.integrations.kedro.data_loader import load_data
from kedro_viz.models.metadata import NodeExtras
from kedro_viz.server import populate_data
import pyarrow.parquet as pq

from .datasets import PriceTable


def port_types(node: Node) -> dict[str, list[str | None]]:
    """Read the callable contract and bind it to the names used in the graph."""
    func = node.func
    hints = get_type_hints(func.__init__ if isclass(func) else func)
    if isinstance(node._inputs, dict):
        bindings = {param: node._inputs[param] for param in signature(func).parameters if param in node._inputs}
    else:
        bindings = dict(zip(signature(func).parameters, node.inputs))
    inputs = [hints.get(param) for param in bindings]
    result = func if isclass(func) else hints.get("return")
    outputs = {}
    if isinstance(node._outputs, str):
        outputs[node._outputs] = result
    elif isinstance(node._outputs, list):
        outputs.update(zip(node._outputs, get_args(result)))
    elif isinstance(node._outputs, dict):
        args = get_args(result)
        if len(args) == 2 and args[0] is str:
            outputs = dict.fromkeys(node.outputs, args[1])
    return {
        label: [re.sub(r"(?:\b[A-Za-z_]\w*\.)+([A-Za-z_]\w*)", r"\1", formatannotation(hint)) if hint is not None else None
                for hint in ports]
        for label, ports in (("Inputs:", inputs), ("Outputs:", [outputs.get(name) for name in node.outputs]))
    }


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

    @app.get("/forecast-port-types")
    def contracts() -> dict[str, dict[str, list[str | None]]]:
        return {task.id: port_types(task.kedro_obj) for task in data_access_manager.nodes.as_list()
                if isinstance(task.kedro_obj, Node)}

    @app.get("/forecast-panel.js")
    def panel_script() -> FileResponse:
        return FileResponse(Path(__file__).with_name("panel.js"), media_type="text/javascript")

    @app.get("/forecast-panel.css")
    def panel_style() -> FileResponse:
        return FileResponse(Path(__file__).with_name("panel.css"), media_type="text/css")

    app.mount("/", create_api_app_from_project(project))
    return app
