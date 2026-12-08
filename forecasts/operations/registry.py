"""Log and resolve immutable model versions in shared MLflow."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import mlflow
from mlflow.artifacts import download_artifacts
from mlflow.pyfunc import PythonModel, PythonModelContext
from pydantic import BaseModel, PositiveInt, model_validator
from yaml import safe_load

from forecasts.daily import ReconstructedEdition, issue_day
from forecasts.operations.artifacts import Nonempty, ObjectPin, under
from forecasts.provenance import digest


class ReplayRequest(BaseModel):
    """Replay the registered archive reference or a locally materialized snapshot."""

    delivery_date: str
    snapshot: str | None = None
    registered_reference: bool = False

    @model_validator(mode="after")
    def select_input(self) -> "ReplayRequest":
        if self.registered_reference == (self.snapshot is not None):
            raise ValueError("Choose either the registered reference or a snapshot")
        if self.snapshot is not None and not self.snapshot.strip():
            raise ValueError("Snapshot path is empty")
        return self


class ReplayModel(PythonModel):
    """Use the production forecast issuer with the bundle retained by MLflow."""

    def load_context(self, context: PythonModelContext) -> None:
        self.bundle = Path(context.artifacts["bundle"])
        reference = context.artifacts.get("reference")
        self.reference = ReconstructedEdition.model_validate_json(Path(reference).read_bytes()) if reference else None

    def predict(self, context: PythonModelContext, model_input: list[ReplayRequest],
                params: dict[str, Any] | None = None) -> list[str]:
        editions = []
        with TemporaryDirectory() as temporary:
            for index, request in enumerate(model_input):
                output = Path(temporary) / f"edition-{index}.json"
                day = date.fromisoformat(request.delivery_date)
                if request.registered_reference:
                    if self.reference is None:
                        raise ValueError("The registered version has no frozen archive reference")
                    issued = issue_day(day, None, self.bundle, output, replay=True, saved_issue=self.reference)
                else:
                    assert request.snapshot is not None
                    issued = issue_day(day, Path(request.snapshot), self.bundle, output, replay=True)
                if not issued:
                    raise ValueError(f"Replay missed {day}: {output.read_text()}")
                editions.append(output.read_text())
        return editions


class Registration(BaseModel):
    """The numbered MLflow version and exact fit it represents."""

    name: Nonempty
    version: PositiveInt
    fit: ObjectPin


def register_bundle(name: str, experiment: str, fit: ObjectPin, bundle: Path,
                    example: ReplayRequest, revision: str, *, reference: Path | None = None) -> Registration:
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
    previous = registration_for_fit(name, fit)
    if previous is not None:
        return previous

    pin = fit.model_dump_json()
    artifacts = {"bundle": str(bundle)}
    if reference is not None:
        artifacts["reference"] = str(reference)
    mlflow.set_experiment(experiment)
    with mlflow.start_run(tags={"fit_sha256": fit.sha256, "source_revision": revision}):
        mlflow.log_dict(fit.model_dump(mode="json"), "fit-pin.json")
        model = mlflow.pyfunc.log_model(
            name="forecast", python_model=ReplayModel(), artifacts=artifacts,
            input_example=[example.model_dump(exclude_none=True, exclude_defaults=True)],
            pip_requirements=[],
        )
        version = mlflow.register_model(model.model_uri, name, tags={"fit_pin": pin, "fit_sha256": fit.sha256})
    return Registration(name=name, version=int(version.version), fit=fit)


def registration_for_fit(name: str, fit: ObjectPin) -> Registration | None:
    """Find a previously registered version for an immutable fit."""
    pin = fit.model_dump_json()
    client = mlflow.MlflowClient()
    page_token = None
    while True:
        page = client.search_model_versions(f"name = '{name}'", page_token=page_token)
        for version in page:
            if version.tags.get("fit_pin") == pin:
                return Registration(name=name, version=int(version.version), fit=fit)
        page_token = page.token
        if not page_token:
            return None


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


def download(registration: Registration, destination: Path, *, reference_sha256: str | None = None) -> Path:
    """Resolve the bundle packaged with a numbered model, without unpickling it."""
    path = Path(download_artifacts(artifact_uri=f"models:/{registration.name}/{registration.version}",
                                   dst_path=str(destination)))
    with (path / "MLmodel").open() as stream:
        metadata = safe_load(stream)
    artifacts = metadata["flavors"]["python_function"]["artifacts"]
    if reference_sha256 is not None:
        reference = artifacts.get("reference")
        if reference is None or digest(under(path, reference["path"])) != reference_sha256:
            raise ValueError("Registered reference edition differs from its pin")
    return under(path, artifacts["bundle"]["path"])
