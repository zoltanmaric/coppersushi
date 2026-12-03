"""Reapprove a verified, eligible model version for the next daily issue."""

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

import mlflow
from pydantic import PositiveInt, TypeAdapter

from forecasts.config import scheduled_fit_date
from forecasts.market import BERLIN
from forecasts.operations.artifacts import ObjectPin, release_lock
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import _resolve_fit, _store
from forecasts.operations.registry import Registration, approved, promote
from forecasts.operations.settings import Settings


def rollback(settings: Settings, version: PositiveInt, reason: str, *, replay_day: date | None = None) -> Registration:
    """Check release evidence and the next delivery month before moving champion."""
    if settings.mlflow_app is None or not reason.strip():
        raise ValueError("Rollback requires a registry and a reason")
    with release_lock(_store(settings), settings.registry_model()):
        return _rollback_locked(settings, version, reason, replay_day)


def _rollback_locked(settings: Settings, version: PositiveInt, reason: str,
                     replay_day: date | None) -> Registration:
    assert settings.mlflow_app is not None
    mlflow.set_tracking_uri(settings.mlflow_app)
    name = settings.registry_model()
    client = mlflow.MlflowClient()
    current = approved(name)
    if current is None or version >= current.version:
        raise ValueError("Rollback requires a version earlier than the current champion")
    candidate = client.get_model_version(name, str(version))
    if candidate.tags.get("approval_confirmed") != "true" or not candidate.tags.get("release_validation"):
        raise ValueError(f"{name} version {version} has no completed approval")
    selected = Registration(name=name, version=version,
                            fit=ObjectPin.model_validate_json(candidate.tags["fit_pin"]))
    now = datetime.now(BERLIN)
    if (replay_day is None) != (settings.replay is None):
        raise ValueError("Supply the delivery date for a replay rollback")
    day = replay_day if replay_day is not None else now.date() + timedelta(days=1)
    _resolve_fit(_store(settings), settings, scheduled_fit_date(day), pin=selected.fit)
    experiment = client.get_experiment_by_name(name)
    if experiment is None:
        raise ValueError(f"No release experiment exists for {name}")
    with mlflow.start_run(experiment_id=experiment.experiment_id,
                          run_name="Model rollback", tags={"source_version": str(current.version),
                                                          "target_version": str(version)}):
        mlflow.log_dict({"reason": reason, "decided_at": now.isoformat(),
                         "from": current.model_dump(mode="json"), "to": selected.model_dump(mode="json")},
                        "rollback.json")
        promote(selected)
    return selected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-pin", type=Path, required=True)
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--replay-day", type=date.fromisoformat)
    args = parser.parse_args()
    version = TypeAdapter(PositiveInt).validate_python(args.version)
    print(rollback(settings_from_pin(args.config_pin.read_text()), version, args.reason,
                   replay_day=args.replay_day).model_dump_json())
