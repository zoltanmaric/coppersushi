"""Preserve the local Metaflow run and its content-addressed artifacts."""

import json
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from forecasts.execution import data_root
from forecasts.provenance import digest

if TYPE_CHECKING:
    from mlflow import MlflowClient


def retain_workflow(client: "MlflowClient", mlflow_run: str, pathspec: str) -> None:
    """Retain the files and data blobs referenced by one Metaflow run."""
    if not re.fullmatch(r"ForecastEvaluation/[0-9]+", pathspec):
        raise ValueError(f"Unrecognized Metaflow run {pathspec}")
    root = data_root() / "metaflow/.metaflow"
    run = root / pathspec
    if not run.is_dir():
        raise FileNotFoundError(f"Metaflow evidence is missing for {pathspec}")
    flow = run.parent
    objects = {
        value
        for manifest in run.rglob("*.data.json")
        for value in json.loads(manifest.read_bytes())["objects"].values()
    }
    with TemporaryDirectory() as temporary:
        package = Path(temporary) / "workflow.tar.gz"
        with tarfile.open(package, "w:gz") as archive:
            archive.add(run, arcname=pathspec)
            for identity in sorted(objects):
                if not re.fullmatch(r"[a-f0-9]{40}", identity):
                    raise ValueError(f"Invalid Metaflow artifact identity in {pathspec}")
                blob = flow / "data" / identity[:2] / identity
                archive.add(blob, arcname=str(blob.relative_to(root)))
        client.log_artifact(mlflow_run, str(package), "metaflow")
        verification = Path(temporary) / "verification"
        verification.mkdir()
        received = Path(client.download_artifacts(mlflow_run, "metaflow/workflow.tar.gz", str(verification)))
        if digest(received) != digest(package):
            raise ValueError(f"Retained workflow evidence differs for {pathspec}")
    client.set_tag(mlflow_run, "metaflow_run", pathspec)
