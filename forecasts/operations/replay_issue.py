"""Reproduce an independently witnessed issue from its original fit and price evidence."""

import argparse
from datetime import date
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import (FitAuthority, ReadReceipt, _eligible_fit_key, _issue_path, _materialize_fit,
                                        _read_registration, _receipt_path, _store, fit_record_path)
from forecasts.operations.settings import Settings


def replay_issued(settings: Settings, day: date, image_repository: str) -> dict[str, float]:
    """Recover the issued version and replay the recorded forecast inputs."""
    if re.fullmatch(r"[a-z0-9][a-z0-9./_-]+", image_repository) is None:
        raise ValueError("Supply the forecast ECR repository without a tag or digest")
    if settings.replay is not None:
        raise ValueError("Replay requires the release pin of a witnessed live issue")
    store = _store(settings)
    edition = store.get(_issue_path(day))
    receipt_object = store.get(_receipt_path(day))
    receipt = ReadReceipt.model_validate_json(receipt_object.data)
    if (receipt.date != day or receipt.edition_version_id != edition.pin.version_id
            or receipt.edition_sha256 != edition.pin.sha256 or receipt.published_at != edition.published_at
            or not edition.published_at <= receipt.observed_at < settings.deadline(day)
            or receipt_object.published_at >= settings.deadline(day)):
        raise ValueError(f"Witness receipt does not verify the saved issue for {day}")
    fit_day = date.fromisoformat(json.loads(edition.data)["fit_month"])
    registration = _read_registration(store, day, required=True) if settings.mlflow_app is not None else None
    if registration is None:
        pointer = store.get(fit_record_path(fit_day))
    else:
        pin = registration.fit
        if pin.bucket != store.bucket or not _eligible_fit_key(store, fit_day, pin.key):
            raise ValueError(f"Selected fit is outside the configured authority for {fit_day}")
        pointer = store.pinned(pin)
    fit = FitAuthority.model_validate_json(pointer.data)
    if (fit.fit_day != fit_day
            or any(pin.bucket != store.bucket or pin.key != store.key(f"bundles/{fit.run_id}/{name}")
                   for name, pin in fit.files.items())):
        raise ValueError(f"Fit record disagrees with saved issue for {day}")
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        _materialize_fit(store, fit, root / "bundle")
        (root / "issued.json").write_bytes(edition.data)
        for helper in ("replay_in_image.py", "compare.py"):
            shutil.copyfile(Path(__file__).with_name(helper), root / helper)
        image = f"{image_repository}@{settings.image_digest}"
        subprocess.run(["docker", "run", "--rm", "--network=none", "--platform=linux/amd64",
                        "--mount", f"type=bind,source={root.resolve()},target=/replay",
                        "--entrypoint", "python", image, "/replay/replay_in_image.py"], check=True)
        return TypeAdapter(dict[str, float]).validate_json((root / "verification.json").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--delivery-date", type=date.fromisoformat, required=True)
    parser.add_argument("--image-repository", required=True)
    args = parser.parse_args()
    print(json.dumps(replay_issued(settings_from_pin(args.config_pin.read_text()), args.delivery_date,
                                   args.image_repository)))
