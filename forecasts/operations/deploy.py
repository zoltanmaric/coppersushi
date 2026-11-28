"""Deploy both Metaflow state machines from committed code and pinned inputs."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import boto3

from forecasts.operations.artifacts import ObjectPin
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.provenance import ROOT


def image_revision(repository: str, digest: str) -> str:
    """Resolve the source label from the pinned image and verify its release tag."""
    ecr = boto3.client("ecr")
    result = ecr.batch_get_image(repositoryName=repository, imageIds=[{"imageDigest": digest}])
    if not result["images"]:
        raise ValueError(f"Missing pinned ECR image {repository}@{digest}")
    manifest = result["images"][0]["imageManifest"].encode()
    if "sha256:" + hashlib.sha256(manifest).hexdigest() != digest:
        raise ValueError("ECR manifest does not match the pinned image digest")
    config_digest = json.loads(manifest)["config"]["digest"]
    blob = ecr.get_download_url_for_layer(repositoryName=repository, layerDigest=config_digest)
    with urlopen(blob["downloadUrl"], timeout=30) as response:
        config = response.read()
    if "sha256:" + hashlib.sha256(config).hexdigest() != config_digest:
        raise ValueError("ECR image configuration does not match the manifest")
    revision = (json.loads(config)["config"].get("Labels") or {}).get("org.opencontainers.image.revision")
    details = ecr.describe_images(repositoryName=repository, imageIds=[{"imageDigest": digest}])
    tags = details["imageDetails"][0].get("imageTags", [])
    revisions = [tag for tag in tags if re.fullmatch("[a-f0-9]{40}", tag)]
    if not isinstance(revision, str) or revisions != [revision]:
        raise ValueError("The embedded Git revision must match the single full Git SHA image tag")
    return revision


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--config-pin", type=Path, required=True)
    args = parser.parse_args()
    pin = ObjectPin.model_validate_json(args.config_pin.read_bytes())
    settings = settings_from_pin(pin.model_dump_json())
    outputs = json.loads(subprocess.check_output(
        ["terraform", f"-chdir={ROOT}/forecasts/infra/aws", "output", "-json", f"-state={args.state.resolve()}"]
    ))
    if settings.bucket != outputs["operations_bucket"]["value"]:
        raise ValueError("Pinned settings point outside the Terraform operations bucket")
    repository = outputs["repository_url"]["value"].split("/", 1)[1]
    revision = image_revision(repository, settings.image_digest)
    image = f"{outputs['repository_url']['value']}@{settings.image_digest}"
    env = {**os.environ, **outputs["metaflow_environment"]["value"], "METAFLOW_BATCH_CONTAINER_IMAGE": image,
           "FORECAST_CONFIG_PIN": pin.model_dump_json(),
           "FORECAST_READER_ROLE": outputs["witness_task_role_arn"]["value"],
           }
    with TemporaryDirectory() as directory:
        release = Path(directory)
        with subprocess.Popen(["git", "archive", revision, "forecasts", "coppersushi/__init__.py",
                               "coppersushi/pipelines", "pyproject.toml", "pixi.lock"], cwd=ROOT,
                              stdout=subprocess.PIPE) as archive:
            assert archive.stdout is not None
            with tarfile.open(fileobj=archive.stdout, mode="r|") as contents:
                contents.extractall(release, filter="data")
            if archive.wait():
                raise ValueError("Unable to load the image revision from Git")
        env["PYTHONPATH"] = str(release)
        for flow in ("monthly_flow.py", "daily_flow.py"):
            subprocess.run([sys.executable, str(release / "forecasts/operations" / flow), "step-functions", "create"],
                           env=env, cwd=release, check=True)


if __name__ == "__main__":
    main()
