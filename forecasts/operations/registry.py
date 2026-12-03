"""Log and resolve immutable model versions in shared MLflow."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import mlflow
from mlflow.artifacts import download_artifacts
from mlflow.pyfunc import PythonModel, PythonModelContext
from pydantic import BaseModel, PositiveInt
from yaml import safe_load

from forecasts.daily import issue_day
from forecasts.operations.artifacts import Nonempty, ObjectPin, under


class ReplayRequest(BaseModel):
    """Inputs to a replay with a locally materialized pinned snapshot."""

    delivery_date: str
    snapshot: str


class ReplayModel(PythonModel):
    """Use the production forecast issuer with the bundle retained by MLflow."""

    def load_context(self, context: PythonModelContext) -> None:
        self.bundle = Path(context.artifacts["bundle"])

    def predict(self, context: PythonModelContext, model_input: list[ReplayRequest],
                params: dict[str, Any] | None = None) -> list[str]:
        editions = []
        with TemporaryDirectory() as temporary:
            for index, request in enumerate(model_input):
                output = Path(temporary) / f"edition-{index}.json"
                day = date.fromisoformat(request.delivery_date)
                if not issue_day(day, Path(request.snapshot), self.bundle, output, replay=True):
                    raise ValueError(f"Replay missed {day}: {output.read_text()}")
                editions.append(output.read_text())
        return editions


class Registration(BaseModel):
    """The numbered MLflow version and exact fit it represents."""

    name: Nonempty
    version: PositiveInt
    fit: ObjectPin


def register_bundle(name: str, experiment: str, fit: ObjectPin, bundle: Path,
                    example: ReplayRequest | None, revision: str) -> Registration:
    """Register the verified bundle, reusing a matching fit on retry."""
    client = mlflow.MlflowClient()
    try:
        client.get_registered_model(name)
    except mlflow.exceptions.MlflowException as error:
        if error.error_code != "RESOURCE_DOES_NOT_EXIST":
            raise
        try:
            client.create_registered_model(name)
        except mlflow.exceptions.MlflowException as conflict:
            if conflict.error_code != "RESOURCE_ALREADY_EXISTS":
                raise
    pin = fit.model_dump_json()
    for version in client.search_model_versions(f"name = '{name}'"):
        if version.tags.get("fit_pin") == pin:
            return Registration(name=name, version=int(version.version), fit=fit)

    mlflow.set_experiment(experiment)
    with mlflow.start_run(tags={"fit_sha256": fit.sha256, "source_revision": revision}):
        mlflow.log_dict(fit.model_dump(mode="json"), "fit-pin.json")
        model = mlflow.pyfunc.log_model(
            name="forecast", python_model=ReplayModel(), artifacts={"bundle": str(bundle)},
            input_example=[example.model_dump()] if example is not None else None,
            pip_requirements=[],
        )
        version = mlflow.register_model(model.model_uri, name, tags={"fit_pin": pin, "fit_sha256": fit.sha256})
    return Registration(name=name, version=int(version.version), fit=fit)


def approved(name: str) -> Registration | None:
    """Resolve the current MLflow alias together with its immutable S3 fit record."""
    client = mlflow.MlflowClient()
    try:
        model = client.get_registered_model(name)
    except mlflow.exceptions.MlflowException as error:
        if error.error_code == "RESOURCE_DOES_NOT_EXIST":
            return None
        raise
    version_number = model.aliases.get("champion")
    if version_number is None:
        return None
    version = client.get_model_version(name, str(version_number))
    return Registration(name=name, version=int(version.version), fit=ObjectPin.model_validate_json(version.tags["fit_pin"]))


def promote(registration: Registration) -> None:
    """Record approval by assigning the alias to this exact registry version."""
    client = mlflow.MlflowClient()
    client.set_registered_model_alias(registration.name, "champion", str(registration.version))
    if approved(registration.name) != registration:
        raise ValueError(f"Champion changed while approving {registration.name} version {registration.version}")
    client.set_model_version_tag(registration.name, str(registration.version), "approval_confirmed", "true")


def download(registration: Registration, destination: Path) -> Path:
    """Resolve the bundle packaged with a numbered model, without unpickling it."""
    path = Path(download_artifacts(artifact_uri=f"models:/{registration.name}/{registration.version}",
                                   dst_path=str(destination)))
    with (path / "MLmodel").open() as stream:
        metadata = safe_load(stream)
    artifact = metadata["flavors"]["python_function"]["artifacts"]["bundle"]["path"]
    return under(path, artifact)
