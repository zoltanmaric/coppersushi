"""Review and promote a distinct verified fit for the current delivery month."""

import argparse
from datetime import date
import json
from pathlib import Path

from forecasts.operations.deploy import image_revision
from forecasts.provenance import checkout_identity
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import fit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--fit-day", type=date.fromisoformat, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--image-repository", required=True, help="Name of the forecast ECR repository")
    args = parser.parse_args()
    settings = settings_from_pin(args.config_pin.read_text())
    revision, dirty = checkout_identity()
    if dirty or image_revision(args.image_repository, settings.image_digest) != revision:
        parser.error("Use a clean checkout at the pinned release image's revision")
    print(json.dumps(fit(settings, args.fit_day, {"workflow": "operator-replacement"},
                         replacement=args.bundle, reason=args.reason)))
