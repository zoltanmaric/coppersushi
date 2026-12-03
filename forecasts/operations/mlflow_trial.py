"""Register a pinned replay bundle and verify it through the forecast issuer."""

import argparse
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

import boto3
import mlflow
from mlflow.pyfunc import PythonModel, PythonModelContext
from pydantic import BaseModel, PositiveInt

from forecasts.config import RunConfig
from forecasts.daily import issue_day
from forecasts.operations.artifacts import Artifacts, ObjectPin, under
from forecasts.operations.compare import compare
from forecasts.operations.jobs import FitAuthority
from forecasts.provenance import digest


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
            output = Path(temporary) / "edition.json"
            for request in model_input:
                day = date.fromisoformat(request.delivery_date)
                if not issue_day(day, Path(request.snapshot), self.bundle, output, replay=True):
                    raise ValueError(f"Replay missed {day}: {output.read_text()}")
                editions.append(output.read_text())
        return editions


class Registration(BaseModel):
    """The numbered MLflow version and exact fit retained for the trial."""

    name: Literal["de-lu-day-ahead-trial"] = "de-lu-day-ahead-trial"
    version: PositiveInt
    fit: ObjectPin


def register(fit: ObjectPin, snapshot: Path, day: date) -> Registration:
    """Download and register one immutable S3 fit in the trial collection."""
    store = Artifacts(boto3.client("s3"), fit.bucket, None)
    authority = FitAuthority.model_validate_json(store.pinned(fit).data)
    client = mlflow.MlflowClient()
    name = "de-lu-day-ahead-trial"
    try:
        client.get_registered_model(name)
    except mlflow.exceptions.MlflowException as error:
        if error.error_code != "RESOURCE_DOES_NOT_EXIST":
            raise
        client.create_registered_model(name)
    for version in client.search_model_versions(f"name = '{name}'"):
        if version.tags.get("fit_sha256") == fit.sha256:
            return Registration(version=int(version.version), fit=fit)

    with TemporaryDirectory() as temporary:
        bundle = Path(temporary)
        for relative, pin in authority.files.items():
            path = under(bundle, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(store.pinned(pin).data)
        mlflow.set_experiment("de-lu-day-ahead-compatibility")
        with mlflow.start_run(tags={"fit_sha256": fit.sha256, "source_revision": authority.revision}):
            mlflow.log_dict(fit.model_dump(mode="json"), "fit-pin.json")
            model = mlflow.pyfunc.log_model(
                name="forecast", python_model=ReplayModel(), artifacts={"bundle": str(bundle)},
                input_example=[ReplayRequest(delivery_date=day.isoformat(), snapshot=str(snapshot)).model_dump()],
            )
            version = mlflow.register_model(model.model_uri, name, tags={"fit_sha256": fit.sha256})
    return Registration(version=int(version.version), fit=fit)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracking-uri", required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--delivery-date", type=date.fromisoformat, required=True)
    parser.add_argument("--result", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("register").add_argument("--fit-pin", type=Path, required=True)
    replay = commands.add_parser("replay")
    replay.add_argument("--registration", type=Path, required=True)
    replay.add_argument("--oracle", type=Path, required=True)
    replay.add_argument("--oracle-sha256", required=True)
    replay.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    mlflow.set_tracking_uri(args.tracking_uri)
    if args.command == "register":
        result = register(ObjectPin.model_validate_json(args.fit_pin.read_bytes()), args.snapshot, args.delivery_date)
        args.result.write_text(result.model_dump_json() + "\n")
        return
    if digest(args.oracle) != args.oracle_sha256:
        parser.error("Replay oracle checksum mismatch")
    result = Registration.model_validate_json(args.registration.read_bytes())
    model = mlflow.pyfunc.load_model(f"models:/{result.name}/{result.version}")
    prediction, = model.predict([ReplayRequest(delivery_date=args.delivery_date.isoformat(),
                                               snapshot=str(args.snapshot)).model_dump()])
    differences = compare(json.loads(args.oracle.read_bytes()), json.loads(prediction),
                          RunConfig.from_dict(json.loads(args.config.read_bytes())))
    args.result.write_text(json.dumps(differences) + "\n")


if __name__ == "__main__":
    main()
