"""Register a pinned replay bundle and verify it through the forecast issuer."""

import argparse
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory


import boto3
import mlflow



from forecasts.config import RunConfig
from forecasts.operations.artifacts import Artifacts, ObjectPin, release_lock, under
from forecasts.operations.compare import compare
from forecasts.operations.jobs import FitAuthority
from forecasts.operations.registry import Registration, ReplayRequest, register_bundle
from forecasts.provenance import digest


def register(fit: ObjectPin, snapshot: Path, day: date) -> Registration:
    """Download and register one immutable S3 fit in the trial collection."""
    store = Artifacts(boto3.client("s3"), fit.bucket, None)
    authority = FitAuthority.model_validate_json(store.pinned(fit).data)
    with TemporaryDirectory() as temporary:
        bundle = Path(temporary)
        for relative, pin in authority.files.items():
            path = under(bundle, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(store.pinned(pin).data)
        with release_lock(store, "de-lu-day-ahead-trial"):
            return register_bundle("de-lu-day-ahead-trial", "de-lu-day-ahead-compatibility", fit,
                                   bundle, ReplayRequest(delivery_date=day.isoformat(), snapshot=str(snapshot)),
                                   authority.revision)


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
