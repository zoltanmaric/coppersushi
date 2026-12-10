"""Publish the declared Kedro graphs for a verified saved-run source revision."""
from importlib.metadata import version
import json
import logging
import shutil
from pathlib import Path
import re
import subprocess
from typing import Any, TypedDict

from forecasts.pipeline_names import PipelineName
from forecasts.provenance import ROOT

NAMES = (PipelineName.BACKTEST, PipelineName.TRAINING, PipelineName.INFERENCE)
GRAPH_DIR = Path(__file__).parent / "graph"
BUNDLE = ("viewer.js", "viewer.css", "viewer.js.LEGAL.txt", "LICENSE.md", "COPYING.txt")


class RegistryGraphs(TypedDict):
    """Native Viz payloads indexed by registered pipeline name."""

    viz_version: str
    pipelines: dict[str, dict[str, Any]]


class CurrentGraphs(RegistryGraphs):
    """Registry graphs tied to one published Git revision."""

    code_revision: str


def build_graphs(run_id: str, revision: str, exploratory: bool) -> dict:
    """Read graph structure only when the checkout can represent the recorded run."""
    identity = {"run_id": run_id, "code_revision": revision}
    if exploratory:
        return identity | {"reason": "This exploratory run could include uncommitted code. Its exact pipeline source cannot be verified."}
    if not _matches_source(revision):
        return identity | {"reason": "The export checkout differs from the recorded source or lacks that revision. Re-export using the run’s clean forecast source."}

    try:
        return {**identity, **_named_graphs()}
    except Exception as error:
        # The independent saved forecast remains readable when Viz cannot publish its graph.
        logging.getLogger(__name__).exception("Kedro-Viz graph export failed for run %s", run_id)
        return identity | {"reason": f"Kedro-Viz could not publish this run’s graphs ({type(error).__name__}). "
                                     "Check the locked environment and the registered workflows, then re-export."}


def publish_current_graphs(output: Path) -> None:
    """Publish the registered pipelines and their source revision with the public page."""
    graph = current_graphs()
    target = output / "graph"
    target.mkdir(parents=True, exist_ok=True)
    for name in BUNDLE:
        shutil.copyfile(GRAPH_DIR / "dist" / name, target / name)
    for name in ("current.html", "current.js", "current.css"):
        shutil.copyfile(GRAPH_DIR / name, target / name)
    (target / "current.json").write_text(json.dumps(graph, allow_nan=False, separators=(",", ":")))


def current_graphs() -> CurrentGraphs:
    """Read the public pipeline registry for the committed forecast source."""
    revision = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    if not _matches_source(revision):
        raise ValueError("Commit the forecast source before publishing the current pipeline graphs")
    return {"code_revision": revision, **_named_graphs(names=None)}


def _named_graphs(names: tuple[PipelineName, ...] | None = NAMES) -> RegistryGraphs:
    from kedro_viz.api.rest.responses.pipelines import GraphAPIResponse, get_pipeline_response  # type: ignore[import-untyped]
    from kedro_viz.data_access import data_access_manager  # type: ignore[import-untyped]
    from kedro_viz.integrations.kedro.data_loader import load_data  # type: ignore[import-untyped]
    from kedro_viz.server import populate_data  # type: ignore[import-untyped]

    viz_version = version("kedro-viz")
    expected = json.loads((GRAPH_DIR / "package.json").read_text())["dependencies"]["@quantumblack/kedro-viz"]
    if viz_version != expected:
        raise ValueError(f"Graph export needs Kedro-Viz {expected}, found {viz_version}")
    catalog, pipelines, _ = load_data(ROOT / "forecasts", env="base", package_name="forecasts")
    graphs = {}
    # __default__ aliases the backtest and needs no duplicate entry in the selector.
    for name in names if names is not None else (key for key in pipelines if key != PipelineName.DEFAULT):
        # A single registered pipeline keeps the component's navigation in the Observatory.
        # Exclude machine-local dataset stats and previews from the published topology.
        data_access_manager.reset_fields()
        populate_data(data_access_manager, catalog, {name: pipelines[name]}, {})
        graph = get_pipeline_response(name)
        if not isinstance(graph, GraphAPIResponse) or graph.selected_pipeline != name:
            raise ValueError(f"Kedro-Viz did not export the registered {name} pipeline")
        # Parameter edges describe dependencies. Resolved values can contain local
        # paths or defaults that differ from the run, so publish no task values.
        response = graph.model_dump(mode="json")
        for node in response["nodes"]:
            if "parameters" in node:
                node["parameters"] = {}
        graphs[name] = response
    return {"viz_version": viz_version, "pipelines": graphs}


def _matches_source(revision: str) -> bool:
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        return False
    # Compare forecast code, its shared source dependencies, catalog and locked
    # environment. Publishing UI and documentation have independent lifecycles.
    paths = ["--", ":(glob)forecasts/**/*.py", "forecasts/conf/base", "forecasts/pyproject.toml",
             ":(glob)coppersushi/**/*.py", "pyproject.toml", "pixi.lock",
             ":(exclude)forecasts/web", ":(exclude,glob)**/tests/**"]
    git = ["git", "-C", str(ROOT)]
    return (subprocess.run([*git, "diff", "--quiet", revision, *paths],
                           stderr=subprocess.DEVNULL).returncode == 0
            and not subprocess.check_output([*git, "ls-files", "--others", "--exclude-standard", *paths]))
