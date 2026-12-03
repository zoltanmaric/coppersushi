"""Preserve the local Metaflow run and its content-addressed artifacts."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from forecasts.execution import data_root
from forecasts.provenance import digest

if TYPE_CHECKING:
    from mlflow import MlflowClient


def retain_workflow(client: "MlflowClient", mlflow_run: str, pathspec: str, *, config: bytes | None) -> None:
    """Retain the files and data blobs referenced by one Metaflow run."""
    if not re.fullmatch(r"ForecastEvaluation/[0-9]+", pathspec):
        raise ValueError(f"Unrecognized Metaflow run {pathspec}")
    root = data_root() / "metaflow/.metaflow"
    run = root / pathspec
    if not run.is_dir():
        raise FileNotFoundError(f"Metaflow evidence is missing for {pathspec}")
    flow = run.parent
    manifests = [json.loads(path.read_bytes())["objects"] for path in run.rglob("*.data.json")]
    objects = {value for manifest in manifests for value in manifest.values()}
    includes_config = any("config" in manifest for manifest in manifests)
    if includes_config:
        if config is None:
            raise FileNotFoundError(f"Missing original config.json for {pathspec}")
        _verify_include(config, pathspec)
    with TemporaryDirectory() as temporary:
        package = Path(temporary) / "workflow.tar.gz"
        with tarfile.open(package, "w:gz") as archive:
            archive.add(run, arcname=pathspec)
            if includes_config:
                assert config is not None
                entry = tarfile.TarInfo(f"{pathspec}/parameters/config.json")
                entry.size = len(config)
                archive.addfile(entry, BytesIO(config))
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
    client.set_tag(mlflow_run, "metaflow_config_export", "retained" if includes_config else "not assigned")
    if includes_config:
        assert config is not None
        client.set_tag(mlflow_run, "metaflow_config_sha256", sha256(config).hexdigest())


def _verify_include(config: bytes, pathspec: str) -> None:
    """Check that the run's actual config parameter matches the portable bytes."""
    if _read_config(pathspec) != config:
        raise ValueError(f"Metaflow config IncludeFile disagrees with config.json for {pathspec}")


def _read_config(pathspec: str) -> bytes:
    # Metadata location and namespace are process-wide in the Metaflow client.
    reader = """
import sys
from metaflow import Step, metadata, namespace

root, pathspec = sys.argv[1:]
metadata(f"local@{root}")
namespace(None)
task = Step(f"{pathspec}/_parameters").task
if task is None:
    raise ValueError(f"No parameter task for {pathspec}")
value = task["config"].data
sys.stdout.buffer.write(value.encode("utf-8") if isinstance(value, str) else value)
"""
    try:
        return subprocess.check_output([sys.executable, "-c", reader, str(data_root() / "metaflow"), pathspec])
    except subprocess.CalledProcessError as error:
        raise ValueError(f"Could not read the recorded Metaflow config for {pathspec}") from error
