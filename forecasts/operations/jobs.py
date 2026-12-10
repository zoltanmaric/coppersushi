"""Run the forecast fit, issue, and independent S3 read steps."""
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Annotated, Any, TYPE_CHECKING
from uuid import uuid4

import boto3
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from forecasts import daily
from forecasts.config import MODEL_METHOD, RunConfig, scheduled_fit_date
from forecasts.inputs.snapshot import canonical, identity
from forecasts.market import BERLIN, cutoff, quarters
from forecasts.model.version import PRICE_MODEL, version_fingerprint, version_id
from forecasts.model.coverage import STATIC_INPUT_POLICY
from forecasts.monthly_fit import fit_bundle
from forecasts.operations.approval import SeedApproval, approved_seed, require_method_approval
from forecasts.operations.artifacts import (Artifacts, MissingArtifact, Nonempty, ObjectPin, RunId, Sha256,
                                           StoredObject, release_lock, sha256, under)
from forecasts.operations.settings import ImageDigest, Settings
from forecasts.provenance import checkout_identity

if TYPE_CHECKING:
    from forecasts.operations.registry import Registration

type Trace = Mapping[str, Any]
type Report = dict[str, Any]


class MonthlyFitManifest(daily.RunManifest):
    """Saved run fields used to verify and publish a production monthly bundle."""

    code_revision: Nonempty
    exploratory: bool


class FitAuthority(BaseModel):
    """Immutable monthly index linking one checked model bundle and its inputs."""

    model_config = ConfigDict(extra="forbid")
    fit_day: date
    fit_cutoff: AwareDatetime
    run_id: RunId
    model_version_id: Nonempty | None = None
    revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
    image_digest: ImageDigest
    snapshot_id: Sha256
    snapshot_files: dict[str, ObjectPin]
    config: ObjectPin
    archive_bucket: Nonempty | None
    files: dict[str, ObjectPin]
    trace: dict[str, Any]


class ReadReceipt(BaseModel):
    """The first complete validated S3 GET of an immutable live issue."""

    model_config = ConfigDict(extra="forbid")
    date: date
    edition_version_id: Nonempty
    edition_sha256: Sha256
    published_at: AwareDatetime
    observed_at: AwareDatetime
    trace: dict[str, Any]


@dataclass(frozen=True)
class WitnessedEdition:
    """A live edition paired with the checked receipt for its exact S3 version."""

    edition: daily.IssuedEdition
    receipt: ReadReceipt


@dataclass(frozen=True)
class _StoredReceipt:
    receipt: ReadReceipt
    version_id: str

    def reader_payload(self) -> Report:
        return dict(self.receipt.model_dump(mode="json"), receipt_version_id=self.version_id)


class ApprovalPending(ValueError):
    """No eligible model is approved for the requested delivery month."""


def fit(settings: Settings, fit_day: date, trace: Trace, *, reason: str | None = None) -> Report:
    """Fit from pinned inputs and retain the standard or replacement fit record."""
    if reason is not None and (settings.mlflow_app is None or not reason.strip()):
        raise ValueError("A replacement requires a registry and operator reason")
    store = _store(settings)
    with _attempt(store, settings, fit_day, "fit", trace) as report, TemporaryDirectory() as temporary:
        if fit_day != scheduled_fit_date(fit_day):
            raise ValueError(f"Fit date must be the first day of a delivery month: {fit_day}")
        if settings.replay is None and _now() < cutoff(fit_day):
            raise ValueError(f"Production fit cutoff has not arrived for {fit_day}")
        root = Path(temporary)
        replacement_key = None
        fit_pin = _seed_fit(store, settings, fit_day) if reason is None else None
        if reason is not None:
            request_hash = sha256(canonical({"reason": reason.strip(), "release": settings.model_dump(mode="json")}))
            replacement_key = f"fits/replacements/{fit_day.isoformat()}/{request_hash}.json"
            try:
                fit_pin = ObjectPin.model_validate_json(store.get(replacement_key).data)
            except MissingArtifact:
                pass
        if reason is None or fit_pin is not None:
            try:
                pointer, authority, _ = _resolve_fit(store, settings, fit_day, pin=fit_pin)
            except MissingArtifact as error:
                if fit_pin is not None or error.key != store.key(fit_record_path(fit_day)):
                    raise
            else:
                report.update(_fit_report(pointer, authority))
                if settings.mlflow_app is not None:
                    _approve_monthly_fit(store, settings, pointer, authority, root, report, reason=reason)
                return report

        config = RunConfig.from_dict(json.loads(store.pinned(settings.config).data))
        if config.snapshot_id != settings.snapshot_id:
            raise ValueError("Pinned run configuration names a different snapshot")
        snapshot = _snapshot(store, settings, root / "snapshot")
        bundle = root / "bundle"
        coverage = root / "coverage" if settings.archive_bucket is not None else None
        try:
            run_id = fit_bundle(fit_day, snapshot, config, bundle, archive_bucket=settings.archive_bucket,
                                coverage_output=coverage)
        finally:
            if coverage is not None and coverage.exists():
                for path in coverage.iterdir():
                    pin = store.retain(f"{report['attempt_path']}/{path.name}", path.read_bytes())
                    report.setdefault("coverage", {})[path.name] = pin.model_dump(mode="json")
        raw = (bundle / "manifest.json").read_bytes()
        manifest = _manifest(raw, fit_day, run_id, settings, expected_config=config)
        if manifest.code_revision != report["revision"]:
            raise ValueError("New fit manifest disagrees with the source revision")
        actual = {path.relative_to(bundle).as_posix() for path in bundle.rglob("*") if path.is_file()}
        if actual != manifest.artifacts.keys() | {"manifest.json"}:
            raise ValueError("Fit manifest must enumerate the complete bundle")
        files = {}
        for name in sorted(actual):
            data = under(bundle, name).read_bytes()
            expected = sha256(raw) if name == "manifest.json" else manifest.artifacts[name]
            if sha256(data) != expected:
                raise ValueError(f"Fit bundle artifact checksum changed: {name}")
            files[name] = store.retain(f"bundles/{run_id}/{name}", data)
        authority = FitAuthority(fit_day=fit_day, fit_cutoff=cutoff(fit_day), run_id=run_id,
                                 revision=manifest.code_revision, image_digest=settings.image_digest,
                                 snapshot_id=settings.snapshot_id, snapshot_files=settings.snapshot_files,
                                 config=settings.config, archive_bucket=settings.archive_bucket, files=files, trace=dict(trace))
        # The immutable pointer is also consumed by earlier release images.
        key = fit_record_path(fit_day) if reason is None else _candidate_path(fit_day, run_id)
        payload = canonical(authority.model_dump(mode="json", exclude={"model_version_id"}))
        store.create(key, payload)
        if replacement_key is not None:
            candidate = store.get(key).pin
            store.create(replacement_key, candidate.model_dump_json().encode())
            fit_pin = ObjectPin.model_validate_json(store.get(replacement_key).data)
        winner, accepted, _ = _resolve_fit(store, settings, fit_day, pin=fit_pin)
        report.update(_fit_report(winner, accepted), candidate_run_id=run_id)
        if settings.mlflow_app is not None:
            _approve_monthly_fit(store, settings, winner, accepted, root, report, reason=reason)
        return report


def issue(settings: Settings, delivery_day: date, trace: Trace) -> Report:
    """Use the delivery month's exact fit to issue an immutable forecast candidate."""
    store = _store(settings)
    with _attempt(store, settings, delivery_day, "issue", trace) as report, TemporaryDirectory() as temporary:
        deadline = settings.deadline(delivery_day)
        live = settings.replay is None
        if live and _now() < cutoff(delivery_day):
            raise ValueError(f"Scheduled issue cutoff has not arrived for {delivery_day}")
        if live and _now() >= deadline:
            raise ValueError(f"Publication deadline already elapsed for {delivery_day}: {deadline.isoformat()}")
        fit_day = scheduled_fit_date(delivery_day)
        root = Path(temporary)
        if settings.mlflow_app is None:
            pointer, authority, _ = _resolve_fit(store, settings, fit_day)
            bundle = _materialize_fit(store, authority, root / "bundle")
        else:
            registration = _issue_registration(store, settings, delivery_day)
            pointer, authority, _ = _resolve_fit(store, settings, fit_day, pin=registration.fit)
            bundle = _registered_bundle(settings.mlflow_app, registration, authority, root)
            report["registration"] = registration.model_dump(mode="json")
        report.update(_fit_report(pointer, authority))
        snapshot = _snapshot(store, settings, root / "snapshot") if settings.archive_bucket is None else None
        output = root / "edition.json"
        try:
            issued = daily.issue_day(delivery_day, snapshot, bundle, output, replay=not live,
                                     archive_bucket=settings.archive_bucket,
                                     publication_deadline=deadline if live else None)
        except daily.RequiredPricesUnavailable as error:
            report["input_manifest"] = error.input_manifest
            raise
        raw = output.read_bytes()
        if not issued:
            report["scientific_miss"] = json.loads(raw)
            raise ValueError(f"Issue missed for {delivery_day}: {report['scientific_miss']['reason']}")
        edition = _validate_edition(raw, settings, delivery_day, authority)
        # Existing witness and rollback readers require the original wire schema.
        raw = edition.model_dump_json(exclude={"model_version_id", "selected_model"}, exclude_unset=True).encode()
        if live and _now() >= deadline:
            raise ValueError(f"Publication deadline elapsed before S3 PUT for {delivery_day}")
        version = store.create(_issue_path(delivery_day), raw)
        winner = store.get(_issue_path(delivery_day))
        _validate_edition(winner.data, settings, delivery_day, authority)
        report.update(candidate_sha256=sha256(raw), issue=winner.pin.model_dump(mode="json"),
                      issue_published_at=winner.published_at.isoformat(), won=version == winner.pin.version_id)
        if version is not None and winner.pin != ObjectPin(bucket=settings.bucket, key=winner.pin.key,
                                                         version_id=version, sha256=sha256(raw)):
            raise ValueError(f"Published issue version or content changed for {delivery_day}")
        if live and winner.published_at >= deadline:
            raise ValueError(f"S3 issue publication missed the deadline for {delivery_day}")
        return report


def witness(settings: Settings, delivery_day: date, trace: Trace) -> Report:
    """Witness the first valid live issue with reader credentials, or read a replay."""
    store = _store(settings)
    with _attempt(store, settings, delivery_day, "witness", trace) as report:
        issue_object, edition, fit_report = _read_candidate(store, settings, delivery_day)
        observed = _now()
        report.update(fit_report, issue=issue_object.pin.model_dump(mode="json"),
                      issue_published_at=issue_object.published_at.isoformat(), observed_at=observed.isoformat())
        if settings.replay is None:
            # A prior authorized witness remains valid when called again after the deadline.
            try:
                evidence = _receipt(store, settings, delivery_day, issue_object, edition)
            except MissingArtifact:
                _validate_remote(settings, delivery_day, edition, issue_object, observed)
                receipt = ReadReceipt(date=delivery_day, edition_version_id=issue_object.pin.version_id,
                                      edition_sha256=issue_object.pin.sha256, published_at=issue_object.published_at,
                                      observed_at=observed, trace=dict(trace))
                store.create(_receipt_path(delivery_day), canonical(receipt.model_dump(mode="json")))
                evidence = _receipt(store, settings, delivery_day, issue_object, edition)
            report["receipt"] = evidence.reader_payload()
        return _reader_payload(issue_object, fit_report, report.get("receipt"))


def read(settings: Settings, delivery_day: date) -> Report:
    """Read by delivery date and require an on-time matching witness in production."""
    store = _store(settings)
    issue_object, edition, fit_report = _read_candidate(store, settings, delivery_day)
    evidence = None if settings.replay is not None else _receipt(store, settings, delivery_day, issue_object, edition)
    return _reader_payload(issue_object, fit_report, evidence.reader_payload() if evidence else None)


def read_witnessed(settings: Settings, delivery_day: date) -> WitnessedEdition:
    """Read typed live forecast values after verifying the fit, edition and receipt."""
    if settings.replay is not None:
        raise ValueError(f"A witnessed edition requires a live forecast for {delivery_day}")
    store = _store(settings)
    stored, edition, _ = _read_candidate(store, settings, delivery_day)
    if not isinstance(edition, daily.IssuedEdition):
        raise ValueError(f"A witnessed edition requires an issued forecast for {delivery_day}")
    evidence = _receipt(store, settings, delivery_day, stored, edition)
    return WitnessedEdition(edition, evidence.receipt)


def check(settings: Settings, delivery_day: date, trace: Trace) -> Report:
    """Record the deadline outcome independently of the scheduled producer."""
    store = _store(settings)
    with _attempt(store, settings, delivery_day, "check", trace) as report:
        if settings.replay is not None or _now() < settings.deadline(delivery_day):
            raise ValueError("Availability checks require a live deadline that has elapsed")
        data = read(settings, delivery_day)
        report["receipt"] = data["availability"]
        return report


def _store(settings: Settings) -> Artifacts:
    return Artifacts(boto3.client("s3"), settings.bucket, settings.replay)


def fit_record_path(fit_day: date) -> str:
    """Relative authority key for the scheduled fit date, in live or replay storage."""
    # First-day publishers and rollback readers must contend on the existing monthly key.
    key = fit_day.strftime("%Y-%m") if fit_day.day == 1 else fit_day.isoformat()
    return f"fits/{key}.json"


def _seed_fit(store: Artifacts, settings: Settings, day: date) -> ObjectPin | None:
    if settings.mlflow_app is None or settings.replay is not None:
        return None
    seed = approved_seed(store, settings)
    if seed is None or not _eligible_fit_key(store, day, seed.fit.key):
        return None

    import mlflow
    from forecasts.operations import registry

    mlflow.set_tracking_uri(settings.mlflow_app)
    return seed.fit if registry.approved(settings.registry_model()) is None else None


def _candidate_path(day: date, run_id: str) -> str:
    return f"fits/candidates/{day.isoformat()}/{run_id}.json"


def _eligible_fit_key(store: Artifacts, day: date, key: str) -> bool:
    prefix = store.key(f"fits/candidates/{day.isoformat()}/")
    return key == store.key(fit_record_path(day)) or re.fullmatch(re.escape(prefix) + r"[0-9a-f]{24}\.json", key) is not None


def _issue_path(day: date) -> str:
    return f"issues/{day.isoformat()}.json"


def _receipt_path(day: date) -> str:
    return f"receipts/{day.isoformat()}.json"


def _snapshot(store: Artifacts, settings: Settings, directory: Path) -> Path:
    directory.mkdir()
    manifest = store.pinned(settings.snapshot_files["manifest.json"]).data
    data = json.loads(manifest)
    expected = {file["file"]: (file["key"], file["sha256"]) for file in data["files"].values()}
    supplied = {name: (pin.key, pin.sha256) for name, pin in settings.snapshot_files.items() if name != "manifest.json"}
    if data["snapshot_id"] != settings.snapshot_id or supplied != expected:
        raise ValueError("Pinned snapshot inventory does not match its manifest")
    (directory / "manifest.json").write_bytes(manifest)
    for name in expected:
        under(directory, name).write_bytes(store.pinned(settings.snapshot_files[name]).data)
    return directory


def _resolve_fit(store: Artifacts, settings: Settings, fit_day: date, *,
                 pin: ObjectPin | None = None) -> tuple[StoredObject, FitAuthority, StoredObject]:
    if pin is not None and (pin.bucket != settings.bucket or not _eligible_fit_key(store, fit_day, pin.key)):
        raise ValueError(f"Registered fit is outside the configured authority for {fit_day}")
    pointer = store.get(fit_record_path(fit_day)) if pin is None else store.pinned(pin)
    authority = FitAuthority.model_validate_json(pointer.data)
    if (authority.fit_day != fit_day or authority.fit_cutoff != cutoff(fit_day)
            or authority.snapshot_id != settings.snapshot_id or authority.snapshot_files != settings.snapshot_files
            or authority.archive_bucket != settings.archive_bucket or authority.config != settings.config):
        raise ValueError(f"Fit pointer has different inputs or a wrong cutoff for {fit_day}")
    if pin is not None and pin.key not in (
        store.key(fit_record_path(fit_day)), store.key(_candidate_path(fit_day, authority.run_id)),
    ):
        raise ValueError(f"Candidate path disagrees with fit identity for {fit_day}")
    for name, pin in authority.files.items():
        under(Path("."), name)
        if pin.bucket != settings.bucket or pin.key != store.key(f"bundles/{authority.run_id}/{name}"):
            raise ValueError(f"Fit artifact refers outside its authority namespace: {name}")
    manifest = store.pinned(authority.files["manifest.json"])
    data = _manifest(manifest.data, fit_day, authority.run_id, settings)
    expected = {name: pin.sha256 for name, pin in authority.files.items() if name != "manifest.json"}
    if data.artifacts != expected or data.code_revision != authority.revision:
        raise ValueError(f"Fit pointer and manifest disagree for {fit_day}")
    if authority.model_version_id is not None and authority.model_version_id != data.model_version_id:
        raise ValueError(f"Fit pointer and model version disagree for {fit_day}")
    return pointer, authority.model_copy(update={"model_version_id": data.model_version_id}), manifest


def _materialize_fit(store: Artifacts, authority: FitAuthority, directory: Path) -> Path:
    for name, pin in authority.files.items():
        path = under(directory, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(store.pinned(pin).data)
    return directory


def _registered_bundle(app: str, registration: "Registration", authority: FitAuthority, root: Path,
                       reference: ObjectPin | None = None) -> Path:
    import mlflow
    from forecasts.operations import registry

    mlflow.set_tracking_uri(app)
    destination = root / "registry"
    destination.mkdir()
    bundle = registry.download(registration, destination, reference_sha256=reference.sha256 if reference else None)
    for name, pin in authority.files.items():
        if sha256(under(bundle, name).read_bytes()) != pin.sha256:
            raise ValueError(f"Registered fit artifact differs from its pin: {name}")
    return bundle


def _approve_monthly_fit(store: Artifacts, settings: Settings, pointer: StoredObject,
                         authority: FitAuthority, root: Path, report: Report, *,
                         reason: str | None = None) -> None:
    with release_lock(store, settings.registry_model()):
        _approve_locked(store, settings, pointer, authority, root, report, reason)


def _approve_locked(store: Artifacts, settings: Settings, pointer: StoredObject, authority: FitAuthority,
                    root: Path, report: Report, reason: str | None) -> None:
    import mlflow
    from forecasts.operations import registry

    assert settings.mlflow_app is not None
    mlflow.set_tracking_uri(settings.mlflow_app)
    name = settings.registry_model()
    current = registry.approved(name)
    previous_day = None
    if current is not None:
        if current.fit == pointer.pin:
            client = mlflow.MlflowClient()
            tags = client.get_model_version(name, str(current.version)).tags
            if "release_validation" not in tags:
                raise ValueError(f"Champion {name} version {current.version} has no release validation")
            if tags.get("approval_confirmed") != "true":
                client.set_model_version_tag(name, str(current.version), "approval_confirmed", "true")
            report["registration"] = current.model_dump(mode="json")
            return
        if reason is not None:
            previous = registry.registration_for_fit(name, pointer.pin)
            if previous is not None:
                tags = mlflow.MlflowClient().get_model_version(name, str(previous.version)).tags
                if tags.get("approval_confirmed") == "true":
                    report.update(registration=previous.model_dump(mode="json"), replacement_already_approved=True)
                    return
        current_fit = FitAuthority.model_validate_json(store.pinned(current.fit).data)
        previous_day = current_fit.fit_day
        if current_fit.fit_day > authority.fit_day:
            raise ValueError(f"Won't replace approval for {current_fit.fit_day} with {authority.fit_day}")
        if current_fit.fit_day == authority.fit_day:
            active_pointer, active, _ = _resolve_fit(store, settings, authority.fit_day, pin=current.fit)
            if reason is None:
                report.update(_fit_report(active_pointer, active), registration=current.model_dump(mode="json"))
                return
            if active.model_version_id == authority.model_version_id:
                raise ValueError("A replacement must contain a distinct fit")
    if reason is not None and previous_day != authority.fit_day:
        raise ValueError("Replacement requires an approved fit for the same delivery month")

    approval_pin = None if settings.replay is not None else require_method_approval(
        store, settings, authority.config, authority.image_digest,
        empty_registry_fit=pointer.pin if current is None else None,
    )
    seed = approved_seed(store, settings) if current is None and settings.replay is None else None
    if seed is not None and seed.fit != pointer.pin:
        seed = None
    if current is None and seed is None and settings.replay is None:
        prefix = store.key(f"receipts/{authority.fit_day:%Y-%m}-")
        witnessed = store.s3.list_objects_v2(Bucket=store.bucket, Prefix=prefix, MaxKeys=1)
        if witnessed.get("Contents"):
            raise ValueError("An empty registry with witnessed forecasts requires an owner-approved seed")
    reference_day = seed.delivery_date if seed is not None else authority.fit_day
    snapshot = None
    if settings.archive_bucket is None:
        snapshot = root / "snapshot"
        if not snapshot.exists():
            _snapshot(store, settings, snapshot)
    bundle = _materialize_fit(store, authority, root / "approved-source")
    from forecasts.operations.compare import compare

    expected = root / "reference.json"
    reference_pin = None
    if settings.archive_bucket is not None:
        key = (f"fits/references/{authority.run_id}.json" if seed is None
               else f"fits/references/{authority.run_id}/seed-{seed.edition_sha256}.json")
        try:
            retained_reference = store.get(key)
        except MissingArtifact:
            if seed is None:
                _build_reference(reference_day, settings, snapshot, bundle, expected, report)
            else:
                _build_seed_reference(store, settings, authority, seed, expected)
            store.create(key, expected.read_bytes())
            retained_reference = store.get(key)
        reference_pin = retained_reference.pin
        expected.write_bytes(retained_reference.data)
        example = registry.ReplayRequest(delivery_date=reference_day.isoformat(), registered_reference=True)
        reference = expected
    else:
        _build_reference(authority.fit_day, settings, snapshot, bundle, expected, report)
        assert snapshot is not None
        example = registry.ReplayRequest(delivery_date=authority.fit_day.isoformat(), snapshot=str(snapshot))
        reference = None

    registration = registry.register_bundle(name, name, pointer.pin, bundle, example, authority.revision,
                                            reference=reference)
    report["registration"] = registration.model_dump(mode="json")
    client = mlflow.MlflowClient()
    version = str(registration.version)
    phase = "registered bundle"
    try:
        downloaded = _registered_bundle(settings.mlflow_app, registration, authority, root, reference_pin)
        output = root / "registered.json"
        command = [sys.executable, "-m", "forecasts.daily", "--delivery-date", reference_day.isoformat(),
                   "--run", str(downloaded), "--output", str(output), "--replay"]
        if snapshot is not None:
            command.extend(("--snapshot", str(snapshot)))
        else:
            command.extend(("--saved-reference", str(expected)))
        phase = "registered replay"
        _run_registered_replay(command, output, report)

        phase = "comparison"
        config = RunConfig.from_dict(json.loads(store.pinned(settings.config).data))
        differences = compare(json.loads(expected.read_bytes()), json.loads(output.read_bytes()), config)
    except Exception as error:
        failure = report.setdefault("validation_failure", {"phase": phase})
        failure["error_type"] = type(error).__name__
        try:
            client.set_model_version_tag(name, version, "release_validation_failure", json.dumps({
                "attempt": report["attempt_path"], "fit_day": authority.fit_day.isoformat(),
                "phase": failure["phase"], "error_type": type(error).__name__,
            }))
        except Exception as tracking_error:
            failure["tracking_error"] = type(tracking_error).__name__
            error.add_note(f"Could not link candidate validation failure: {tracking_error}")
        raise
    evidence = {"fit_day": authority.fit_day.isoformat(), "max_absolute_difference": differences,
                "absolute_tolerance": config.tolerance.absolute, "relative_tolerance": config.tolerance.relative,
                "reason": reason or "scheduled refit", "previous_version": current.version if current else None,
                "method_approval": approval_pin.model_dump(mode="json") if approval_pin else None,
                "reference_edition": reference_pin.model_dump(mode="json") if reference_pin else None,
                "seed": seed.model_dump(mode="json") if seed is not None else None}
    if settings.replay is None:
        # A retry started before rollover can finish after it. Only today's eligible
        # month can change the live alias. Concurrent retries of that month share a fit.
        next_delivery = _now().astimezone(BERLIN).date() + timedelta(days=1)
        if scheduled_fit_date(next_delivery) != authority.fit_day:
            raise ValueError(f"Fit {authority.fit_day} is no longer eligible for routine promotion")
    client.set_model_version_tag(name, version, "release_validation", json.dumps(evidence))
    registry.promote(registration)
    report["release_validation"] = evidence


def _build_seed_reference(store: Artifacts, settings: Settings, authority: FitAuthority,
                          seed: SeedApproval, output: Path) -> None:
    day = seed.delivery_date
    edition_object = store.get(_issue_path(day))
    if edition_object.pin.sha256 != seed.edition_sha256:
        raise ValueError(f"Witnessed seed edition digest disagrees with approval for {day}")
    edition = _validate_edition(edition_object.data, settings, day, authority)
    if not isinstance(edition, daily.IssuedEdition) or edition.input_cutoff != cutoff(day):
        raise ValueError(f"Seeding requires a witnessed archive edition at the information cutoff for {day}")
    _receipt(store, settings, day, edition_object, edition)
    reference = edition.model_dump(mode="json", exclude_unset=True)
    reference.update(status="reconstructed", mode="reconstruction", issued_at=None,
                     deadline=edition.input_cutoff.isoformat())
    output.write_bytes(canonical(reference))


def _build_reference(day: date, settings: Settings, snapshot: Path | None, bundle: Path,
                     output: Path, report: Report) -> None:
    try:
        issued = daily.issue_day(day, snapshot, bundle, output, replay=True, archive_bucket=settings.archive_bucket)
    except daily.RequiredPricesUnavailable as error:
        report["validation_failure"] = {"phase": "reference", "input_manifest": error.input_manifest}
        raise
    if not issued:
        report["validation_failure"] = {"phase": "reference", "edition": json.loads(output.read_bytes())}
        raise ValueError(f"Approval reference missed {day}: {report['validation_failure']['edition']['reason']}")


def _run_registered_replay(command: list[str], output: Path, report: Report) -> None:
    try:
        subprocess.run(command, check=True, stderr=subprocess.PIPE, text=True)
    except subprocess.CalledProcessError as error:
        failure: Report = {"phase": "registered", "exit_code": error.returncode}
        if output.is_file():
            failure["edition"] = json.loads(output.read_bytes())
        if error.stderr:
            failure["stderr"] = error.stderr[-16_384:]
            for line in error.stderr.splitlines():
                if not line.startswith("{"):
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict) and "input_manifest" in message:
                    failure["diagnostic"] = message
                    break
        report["validation_failure"] = failure
        raise


def _selection_path(day: date) -> str:
    return f"fits/selections/{day.isoformat()}.json"


def _read_registration(store: Artifacts, day: date, *, required: bool = False) -> "Registration | None":
    from forecasts.operations.registry import Registration

    try:
        selected = store.get(_selection_path(day))
    except MissingArtifact:
        if required:
            raise
        return None
    return Registration.model_validate_json(selected.data)


def _issue_registration(store: Artifacts, settings: Settings, day: date) -> "Registration":
    import mlflow
    from forecasts.operations import registry

    existing = _read_registration(store, day)
    if existing is not None:
        return existing
    assert settings.mlflow_app is not None
    mlflow.set_tracking_uri(settings.mlflow_app)
    fit_day = scheduled_fit_date(day)
    selected = registry.approved(settings.registry_model())
    if selected is None:
        raise ApprovalPending(f"No champion is assigned for delivery {day}; expected fit month {fit_day}")
    if not _eligible_fit_key(store, fit_day, selected.fit.key):
        raise ApprovalPending(f"Champion version {selected.version} points to {selected.fit.key}; "
                              f"delivery {day} requires fit month {fit_day}")
    _resolve_fit(store, settings, fit_day, pin=selected.fit)
    store.create(_selection_path(day), selected.model_dump_json().encode())
    winner = _read_registration(store, day)
    if winner is None:
        raise ValueError(f"Model selection for {day} is missing after publication")
    return winner


def _manifest(raw: bytes, fit_day: date, run_id: str, settings: Settings,
              *, expected_config: RunConfig | None = None) -> MonthlyFitManifest:
    manifest = MonthlyFitManifest.model_validate_json(raw)
    # The run ID covers the full original payload, including extra provenance fields.
    actual = json.loads(raw)
    del actual["run_id"]
    config = RunConfig.from_dict(actual["config"])
    if expected_config is not None and actual["config"] != expected_config.to_dict():
        raise ValueError("New fit manifest disagrees with the pinned configuration")
    expected_rows = sum(1 for _ in quarters(config.train_start, fit_day))
    if (manifest.kind != "monthly_fit" or manifest.run_id != run_id or identity(actual)[:24] != run_id
            or manifest.fit_day != fit_day or manifest.fit_cutoff_utc != cutoff(fit_day)
            or manifest.exploratory is not False or manifest.input_policy != STATIC_INPUT_POLICY
            or manifest.model_method != MODEL_METHOD or config.snapshot_id != settings.snapshot_id
            or expected_rows <= 0 or manifest.training_rows != expected_rows
            or manifest.expected_training_rows != expected_rows):
        raise ValueError(f"Invalid monthly fit manifest for {fit_day}")
    model_dir = f"models/{fit_day.isoformat()}"
    required = {"config.json", "snapshot-manifest.json", f"{model_dir}/reference.json",
                f"{model_dir}/failures.json", *(f"{model_dir}/{name}.cbm" for name in config.features)}
    if settings.archive_bucket is not None:
        required.update(("coverage.json", "selections.parquet"))
    if (set(manifest.artifacts) != required
            or manifest.artifacts["config.json"] != sha256(canonical(config.to_dict()))):
        raise ValueError(f"Incomplete monthly bundle artifacts for {fit_day}")
    hashes = {Path(name).name: checksum for name, checksum in manifest.artifacts.items()
              if name.startswith(f"{model_dir}/")}
    fingerprint = version_fingerprint(hashes, config.snapshot_id, config.train_start, fit_day, cutoff(fit_day),
                                      expected_rows)
    expected_version = version_id(fit_day, fingerprint)
    if manifest.model_version_id is not None or manifest.model_fingerprint is not None:
        if manifest.model_version_id != expected_version or manifest.model_fingerprint != fingerprint:
            raise ValueError(f"Model identity differs from pinned artifacts for {fit_day}")
    return manifest.model_copy(update={"model_version_id": expected_version, "model_fingerprint": fingerprint})


def _fit_report(pointer: StoredObject, authority: FitAuthority) -> Report:
    return {"fit": pointer.pin.model_dump(mode="json"), "run_id": authority.run_id,
            "model_version_id": authority.model_version_id,
            "run_manifest_sha256": authority.files["manifest.json"].sha256,
            "fit_image_digest": authority.image_digest,
            "model_hashes": {name: pin.sha256 for name, pin in authority.files.items() if name.endswith(".cbm")}}


def _validate_edition(raw: bytes, settings: Settings, day: date, fit: FitAuthority) -> daily.IssuedEdition | daily.ReconstructedEdition:
    edition: daily.IssuedEdition | daily.ReconstructedEdition
    if settings.replay is None:
        edition = daily.validate_issued_edition(raw, delivery_date=day, publication_deadline=settings.deadline(day))
    else:
        edition = daily.validate_reconstructed_edition(raw, delivery_date=day)
        expected_snapshot = settings.snapshot_id if settings.archive_bucket is None else None
        if edition.snapshot_id != expected_snapshot:
            raise ValueError(f"Unexpected replay snapshot for {day}")
    if (edition.run_id != fit.run_id or edition.run_manifest_sha256 != fit.files["manifest.json"].sha256
            or edition.training_snapshot_id != fit.snapshot_id
            or (edition.model_version_id is not None and edition.model_version_id != fit.model_version_id)):
        raise ValueError(f"Issue for {day} disagrees with its immutable fit")
    return edition


def _read_candidate(store: Artifacts, settings: Settings, day: date) -> tuple[StoredObject, daily.IssuedEdition | daily.ReconstructedEdition, Report]:
    # Resolve the fit before the final GET so processing the forecast and its receipt can
    # begin as soon as the response body has been consumed.
    registration = _read_registration(store, day, required=True) if settings.mlflow_app is not None else None
    pointer, fit, _ = _resolve_fit(store, settings, scheduled_fit_date(day),
                                   pin=registration.fit if registration is not None else None)
    candidate = store.get(_issue_path(day))
    edition = _validate_edition(candidate.data, settings, day, fit)
    report = _fit_report(pointer, fit)
    if registration is not None:
        report["registration"] = registration.model_dump(mode="json")
    return candidate, edition, report


def _validate_remote(settings: Settings, day: date, edition: daily.IssuedEdition | daily.ReconstructedEdition, issue_object: StoredObject,
                     observed: datetime) -> None:
    if not isinstance(edition, daily.IssuedEdition):
        raise ValueError(f"A live read requires an issued forecast for {day}")
    # S3's LastModified has second precision. The SLA and server timestamps are
    # compared conservatively, and a full validated GET has its own precise time.
    if (issue_object.published_at >= settings.deadline(day)
            or issue_object.published_at < edition.issued_at.replace(microsecond=0)):
        raise ValueError(f"Invalid S3 publication time for {day}: {issue_object.published_at.isoformat()}")
    daily.validate_publication_times(edition, published_at=issue_object.published_at, first_observed_at=observed)


def _receipt(store: Artifacts, settings: Settings, day: date, issue_object: StoredObject, edition: daily.IssuedEdition | daily.ReconstructedEdition) -> _StoredReceipt:
    stored = store.get(_receipt_path(day))
    if stored.published_at >= settings.deadline(day):
        raise ValueError(f"First-read receipt reached S3 after the deadline for {day}")
    receipt = ReadReceipt.model_validate_json(stored.data)
    if (receipt.date != day or receipt.edition_version_id != issue_object.pin.version_id
            or receipt.edition_sha256 != issue_object.pin.sha256 or receipt.published_at != issue_object.published_at):
        raise ValueError(f"Availability receipt version, digest or publication time disagrees for {day}")
    _validate_remote(settings, day, edition, issue_object, receipt.observed_at)
    return _StoredReceipt(receipt, stored.pin.version_id)


def _reader_payload(issue_object: StoredObject, fit_report: Report, receipt: Report | None) -> Report:
    data = json.loads(issue_object.data)
    data.update(model_version_id=fit_report["model_version_id"], selected_model=PRICE_MODEL, fit_receipt=fit_report)
    if receipt is not None:
        data["availability"] = receipt
    return data


@contextmanager
def _attempt(store: Artifacts, settings: Settings, day: date, step: str, trace: Trace) -> Iterator[Report]:
    started = monotonic()
    path = f"attempts/{day.isoformat()}/{step}-{uuid4()}"
    report: Report = {"day": day.isoformat(), "step": step, "trace": dict(trace), "attempt_path": path,
              "batch_job_id": os.environ.get("AWS_BATCH_JOB_ID"),
              "batch_job_attempt": os.environ.get("AWS_BATCH_JOB_ATTEMPT"),
              "image_digest": settings.image_digest, "snapshot_id": settings.snapshot_id,
              "snapshot_files": {name: pin.model_dump(mode="json") for name, pin in settings.snapshot_files.items()},
              "config": settings.config.model_dump(mode="json"), "started_at": _now().isoformat()}
    store.retain(f"{path}/started.json", canonical(report))
    try:
        report["revision"], _ = checkout_identity()
        yield report
    except Exception as error:
        report.update(status="failed", reason=str(error), error_type=type(error).__name__)
        raise
    else:
        report["status"] = "complete"
    finally:
        report.update(finished_at=_now().isoformat(), wall_seconds=monotonic() - started,
                      cgroup_peak_bytes=_cgroup_peak())
        store.retain(f"{path}/result.json", canonical(report))


def _cgroup_peak() -> int | None:
    for path in (Path("/sys/fs/cgroup/memory.peak"), Path("/sys/fs/cgroup/memory/memory.max_usage_in_bytes")):
        try:
            return int(path.read_text().strip())
        except (OSError, ValueError):
            continue
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc)
