"""Reproduce an independently witnessed issue from its original fit and price evidence."""

import argparse
from datetime import date
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from forecasts.config import RunConfig, scheduled_fit_date
from forecasts.daily import IssuedEdition, ReconstructedEdition
from forecasts.operations.artifacts import ObjectPin
from forecasts.operations.compare import compare
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import _materialize_fit, _resolve_fit, _store, read
from forecasts.operations.settings import Settings


def replay_issued(settings: Settings, day: date, image_repository: str) -> dict[str, float]:
    """Recover the issued version and replay the recorded forecast inputs."""
    if re.fullmatch(r"[a-z0-9][a-z0-9./_-]+", image_repository) is None:
        raise ValueError("Supply the forecast ECR repository without a tag or digest")
    result = read(settings, day)
    fields = IssuedEdition.model_fields
    saved = IssuedEdition.model_validate_json(json.dumps({key: value for key, value in result.items() if key in fields}))
    store = _store(settings)
    _, fit, _ = _resolve_fit(store, settings, scheduled_fit_date(day),
                            pin=ObjectPin.model_validate(result["fit_receipt"]["fit"]))
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        bundle = _materialize_fit(store, fit, root / "bundle")
        (root / "issued.json").write_text(saved.model_dump_json())
        shutil.copyfile(Path(__file__).with_name("replay_in_image.py"), root / "replay_in_image.py")
        image = f"{image_repository}@{settings.image_digest}"
        subprocess.run(["docker", "run", "--rm", "--network=none", "--platform=linux/amd64",
                        "--mount", f"type=bind,source={root.resolve()},target=/replay",
                        "--entrypoint", "python", image, "/replay/replay_in_image.py"], check=True)
        reproduced = ReconstructedEdition.model_validate_json((root / "replay.json").read_bytes())
        for field in ("prediction_revision", "source_sha256", "pixi_lock_sha256"):
            if getattr(reproduced, field) != getattr(saved, field):
                raise ValueError(f"Replay image differs from the original issuer for {field}")
        config = RunConfig.from_dict(json.loads((bundle / "config.json").read_bytes()))
        return compare(saved.model_dump(mode="json"), reproduced.model_dump(mode="json"), config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--delivery-date", type=date.fromisoformat, required=True)
    parser.add_argument("--image-repository", required=True)
    args = parser.parse_args()
    print(json.dumps(replay_issued(settings_from_pin(args.config_pin.read_text()), args.delivery_date,
                                   args.image_repository)))
