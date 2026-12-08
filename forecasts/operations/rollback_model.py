"""Reapprove a verified, eligible model version for the next daily issue."""

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

import mlflow
from pydantic import PositiveInt, TypeAdapter

from forecasts.config import scheduled_fit_date
from forecasts.inputs.snapshot import canonical
from forecasts.market import BERLIN
from forecasts.operations.artifacts import ObjectPin, release_lock, sha256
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
    if current is None or version > current.version:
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
    fit_day = scheduled_fit_date(day)
    _resolve_fit(_store(settings), settings, fit_day, pin=selected.fit)
    experiment = client.get_experiment_by_name(name)
    if experiment is None:
        raise ValueError(f"No release experiment exists for {name}")
    request = sha256(canonical({"reason": reason.strip(), "target": selected.model_dump(mode="json"),
                                "fit_day": fit_day.isoformat(), "release": settings.model_dump(mode="json")}))
    if version == current.version:
        if selected != current:
            raise ValueError("Current champion changed while reading rollback evidence")
        previous = client.search_runs(
            [experiment.experiment_id],
            filter_string=f"tags.rollback_request = '{request}' AND tags.decision_recorded = 'true'",
            order_by=["attributes.start_time DESC"], max_results=1,
        )
        if not previous:
            raise ValueError("Rollback requires a version earlier than the current champion")
        client.set_terminated(previous[0].info.run_id, status="FINISHED")
        return selected
    with mlflow.start_run(experiment_id=experiment.experiment_id,
                          run_name="Model rollback", tags={"source_version": str(current.version),
                                                          "target_version": str(version),
                                                          "rollback_request": request}) as audit:
        mlflow.log_dict({"reason": reason, "decided_at": now.isoformat(),
                         "from": current.model_dump(mode="json"), "to": selected.model_dump(mode="json")},
                        "rollback.json")
        client.set_tag(audit.info.run_id, "decision_recorded", "true")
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
