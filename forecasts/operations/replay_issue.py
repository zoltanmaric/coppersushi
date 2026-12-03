"""Reproduce an independently witnessed issue from its original fit and price evidence."""

import argparse
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from forecasts.config import RunConfig, scheduled_fit_date
from forecasts.daily import IssuedEdition, issue_day
from forecasts.operations.artifacts import ObjectPin
from forecasts.operations.compare import compare
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import _materialize_fit, _resolve_fit, _store, read
from forecasts.operations.settings import Settings


def replay_issued(settings: Settings, day: date) -> dict[str, float]:
    """Recover the issued version and replay the recorded forecast inputs."""
    result = read(settings, day)
    fields = IssuedEdition.model_fields
    saved = IssuedEdition.model_validate_json(json.dumps({key: value for key, value in result.items() if key in fields}))
    store = _store(settings)
    _, fit, _ = _resolve_fit(store, settings, scheduled_fit_date(day),
                            pin=ObjectPin.model_validate(result["fit_receipt"]["fit"]))
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        bundle = _materialize_fit(store, fit, root / "bundle")
        output = root / "replay.json"
        if not issue_day(day, None, bundle, output, replay=True, saved_issue=saved):
            raise ValueError(f"Could not replay saved edition for {day}: {output.read_text()}")
        config = RunConfig.from_dict(json.loads((bundle / "config.json").read_bytes()))
        return compare(saved.model_dump(mode="json"), json.loads(output.read_bytes()), config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--delivery-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    print(json.dumps(replay_issued(settings_from_pin(args.config_pin.read_text()), args.delivery_date)))
