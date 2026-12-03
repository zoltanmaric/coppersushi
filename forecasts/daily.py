"""Issue or read a day-ahead forecast edition."""
import argparse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import polars as pl
from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints, field_validator, model_validator,
)

from coppersushi.pipelines.market_data.resolution import (
    FORECAST_POLICY, ConflictingPrices, DerivedPrice, PolicyId, PublishedPrice,
)
from forecasts.config import MODEL_METHOD, QUANTILES, RunConfig, scheduled_fit_date
from forecasts.inputs.fresh_sources import required_lag_dates
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.contracts import Reference
from forecasts.model.coverage import STATIC_INPUT_POLICY
from forecasts.provenance import checkout_identity, digest, source_hashes
from forecasts import market
from forecasts.market import BERLIN, quarters, require_quarters
from forecasts.inputs.input_types import Report
from forecasts.inputs.market_archive import ArchiveHistory, SelectedHistory
from forecasts.inputs.selection import InputReader, PriceHistoryReader
from forecasts.model.version import PRICE_MODEL, version_fingerprint, version_id
from forecasts.inputs.snapshot import read_local
from forecasts.model.features import live_feature_request, historical_feature_request
from forecasts.training.fit import PublishedFit, read_model_files
from forecasts.inference.pipeline import run_inference


def main() -> None:
    """Issue from archived editions or explicitly reconstruct a frozen snapshot."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read", type=Path, metavar="EDITION", help="Read the edition and record first observed availability")
    parser.add_argument("--delivery-date", type=date.fromisoformat)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--snapshot", type=Path, help="Frozen historical snapshot; requires --replay")
    source.add_argument("--saved-reference", type=Path, help="Frozen archive-backed reference edition; requires --replay")
    source.add_argument("--archive-bucket", help="Private market archive; defaults to COPPERSUSHI_CACHE_BUCKET")
    parser.add_argument("--run", type=Path, help="Saved monthly fits and their manifest")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--publication-deadline", type=datetime.fromisoformat, metavar="TIMESTAMP",
                        help="Timezone-aware live publication deadline; defaults to the 11:00 Berlin cutoff")
    parser.add_argument("--replay", action="store_true", help="Reconstruct at the historical cutoff")
    args = parser.parse_args()
    if args.read:
        if any((args.delivery_date, args.snapshot, args.saved_reference, args.archive_bucket, args.run, args.output, args.replay)):
            parser.error("--read accepts only the edition path and optional --publication-deadline")
        print(json.dumps(read_edition(args.read, publication_deadline=args.publication_deadline), allow_nan=False))
        return
    if not all((args.delivery_date, args.run, args.output)):
        parser.error("Issuance requires --delivery-date, --run and --output")
    if args.replay and args.publication_deadline is not None:
        parser.error("--publication-deadline applies to live editions")
    if (args.snapshot or args.saved_reference) and not args.replay:
        parser.error("--snapshot and --saved-reference require --replay")
    bucket = (None if args.snapshot or args.saved_reference
              else args.archive_bucket or os.environ.get("COPPERSUSHI_CACHE_BUCKET"))
    if not (args.snapshot or args.saved_reference or bucket):
        parser.error("Set --archive-bucket or COPPERSUSHI_CACHE_BUCKET, or supply replay inputs")
    saved = ReconstructedEdition.model_validate_json(args.saved_reference.read_bytes()) if args.saved_reference else None
    try:
        issued = issue_day(args.delivery_date, args.snapshot, args.run, args.output,
                           replay=args.replay, archive_bucket=bucket, publication_deadline=args.publication_deadline,
                           saved_issue=saved)
    except RequiredPricesUnavailable as error:
        print(json.dumps({"status": "retryable", "reason": str(error), "input_manifest": error.input_manifest}),
              file=sys.stderr)
        raise SystemExit(1) from error
    if not issued:
        raise SystemExit(1)


class RequiredPricesUnavailable(ValueError):
    """A retryable issue attempt, with every selected or unavailable input."""

    def __init__(self, message: str, input_manifest: Report) -> None:
        super().__init__(message)
        self.input_manifest = input_manifest


def issue_day(day: date, snapshot: Path | None, run: Path, output: Path, *, replay: bool,
              archive_bucket: str | None = None, publication_deadline: datetime | None = None,
              saved_issue: "IssuedEdition | ReconstructedEdition | None" = None) -> bool:
    """Publish one local edition, selecting live inputs no later than 11:00 Berlin.

    The optional live publication deadline permits the file to finish later that day.
    """
    started = datetime.now(timezone.utc)
    information_cutoff = market.cutoff(day)
    if replay and publication_deadline is not None:
        raise ValueError("Publication deadline applies to live editions")
    deadline = _publication_deadline(information_cutoff, publication_deadline)
    issue_date = information_cutoff.astimezone(BERLIN).date()
    if sum(value is not None for value in (snapshot, archive_bucket, saved_issue)) != 1:
        raise ValueError("Choose exactly one issue input: market archive, snapshot or saved issue")
    if saved_issue is not None and (not replay or saved_issue.delivery_date != day
                                    or saved_issue.input_cutoff != information_cutoff
                                    or saved_issue.input_manifest is None):
        raise ValueError("A saved archive edition must match the delivery date and historical cutoff")
    if snapshot is not None and not replay:
        raise ValueError("Live issuance requires the market archive")
    if archive_bucket and replay and started < information_cutoff:
        raise ValueError("Archive replay requires a delivery day whose issue cutoff has passed")
    if not replay and started.astimezone(BERLIN).date() < issue_date:
        raise ValueError("Live issue opens on the day before delivery")
    input_cutoff = information_cutoff if replay else min(started, information_cutoff)
    manifest = RunManifest.model_validate_json((run / "manifest.json").read_bytes())
    fold = scheduled_fit_date(day)
    if manifest.input_policy != STATIC_INPUT_POLICY:
        raise ValueError(f"Fit {manifest.run_id} lacks proof of complete historical training; refit {fold}")
    monthly_bundle = manifest.kind == "monthly_fit" or manifest.fit_day is not None
    if monthly_bundle and manifest.fit_day != fold:
        raise ValueError("Bundle fit day must match the first day of the requested delivery month")
    model_dir = run / "models" / fold.isoformat()
    config_file = run / "config.json"
    failures_file = model_dir / "failures.json"
    reference_file = model_dir / "reference.json"

    def verify(path: Path) -> None:
        relative = path.relative_to(run).as_posix()
        expected = manifest.artifacts.get(relative)
        if expected is None:
            raise ValueError(f"Run manifest does not list artifact: {relative}")
        if digest(path) != expected:
            raise ValueError(f"Run artifact checksum mismatch: {path.name}")

    for path in (config_file, failures_file, reference_file):
        verify(path)
    config = RunConfig.from_dict(json.loads(config_file.read_text()))
    if manifest.model_method != config.model_method:
        raise ValueError(f"Fit {manifest.run_id} does not declare the configured method {config.model_method}")
    if not monthly_bundle and not config.evaluation_start <= day < config.end_exclusive:
        raise ValueError("Delivery day is outside the saved monthly fit window")
    window = required_training_window(day, config.train_start)
    training_rows = sum(1 for _ in quarters(window.start, fold))
    if monthly_bundle:
        if manifest.training_window is not None and manifest.training_window != window:
            raise ValueError(f"Training window in fit {manifest.run_id} does not match the requested month and config")
        if (manifest.fit_cutoff_utc != window.label_cutoff_utc or not training_rows
                or manifest.training_rows != training_rows or manifest.expected_training_rows != training_rows):
            raise ValueError(f"Invalid training coverage in fit {manifest.run_id} for {fold}; expected {training_rows} quarters")
    reference = _SavedReference.model_validate_json(reference_file.read_bytes()).to_reference(config)
    models = read_model_files(model_dir, config.features.keys(), verify_model=verify)
    model_hashes = {path.name: manifest.artifacts[path.relative_to(run).as_posix()]
                    for path in [reference_file, failures_file, *(model_dir / f"{name}.cbm" for name in models)]}
    fingerprint = version_fingerprint(model_hashes, config.snapshot_id, window.start, fold,
                                      window.label_cutoff_utc, training_rows)
    model_version = version_id(fold, fingerprint)
    if manifest.model_version_id is not None or manifest.model_fingerprint is not None:
        if manifest.model_version_id != model_version or manifest.model_fingerprint != fingerprint:
            raise ValueError(f"Model identity differs from verified artifacts for {fold}")
    fit_manifest_digest = digest(run / "manifest.json")
    reader: PriceHistoryReader
    input_evidence: Report

    mode = "reconstruction" if replay else "live"

    def missed_edition(reason: str, evidence: Report) -> Report:
        return {
            "delivery_date": day.isoformat(), "status": "missed", "mode": mode,
            "recorded_at": datetime.now(timezone.utc).isoformat(), "deadline": deadline.isoformat(),
            "input_cutoff": input_cutoff.isoformat(), "run_id": manifest.run_id, "fit_month": fold.isoformat(), "model_version_id": model_version,
            "run_manifest_sha256": fit_manifest_digest, "reason": reason, **evidence,
        }

    def record_miss(reason: str, evidence: Report) -> bool:
        _write_edition(output, missed_edition(reason, evidence))
        return False

    if saved_issue is not None:
        saved = saved_issue.input_manifest
        assert saved is not None
        reader = SelectedHistory(day, saved.cutoff, list(saved.prices))
        input_evidence = {"input_manifest": saved.model_dump(mode="json")}
    elif archive_bucket is not None:
        try:
            archive = ArchiveHistory(archive_bucket, day, input_cutoff)
            missing = archive.missing()
            if missing and input_cutoff < information_cutoff:
                if datetime.now(timezone.utc) < information_cutoff:
                    raise RequiredPricesUnavailable(
                        f"{len(missing)} required price quarters unavailable by {input_cutoff}",
                        archive.input_manifest(),
                    )
                input_cutoff = information_cutoff
                archive = ArchiveHistory(archive_bucket, day, input_cutoff)
                missing = archive.missing()
        except ConflictingPrices as conflict:
            return record_miss("conflicting_price_evidence", {"input_manifest": {
                "policy": FORECAST_POLICY.id,
                "cutoff": input_cutoff.isoformat(),
                "prices": [{
                    "kind": "conflict",
                    "zone": conflict.zone,
                    "interval": conflict.interval.isoformat(),
                    "implied_price": str(conflict.implied_price) if conflict.implied_price is not None else None,
                    "evidence": [row.model_dump(mode="json") for row in conflict.evidence],
                }],
            }})
        input_evidence = {"input_manifest": archive.input_manifest()}
        if missing:
            return record_miss("required_prices_unavailable_at_cutoff", input_evidence)
        if not replay and datetime.now(timezone.utc) > deadline:
            return record_miss("issuance_window_passed", input_evidence)
        reader = archive
    else:
        assert snapshot is not None
        snapshot_manifest, tables = read_local(snapshot)
        input_evidence = {"snapshot_id": snapshot_manifest["snapshot_id"]}
        reader = InputReader(tables)
    request = historical_feature_request(day, require_complete=True) if replay else live_feature_request(day, input_cutoff, require_complete=True)
    fit = PublishedFit(models, reference, window, config, model_version)
    forecast = run_inference(reader, fit, request)
    created = datetime.now(timezone.utc)
    if not replay and created > deadline:
        return record_miss("deadline_passed_during_prediction", input_evidence)
    source = Path(__file__).resolve().parent
    payload = {
        "delivery_date": day.isoformat(), "status": "reconstructed" if replay else "issued",
        "mode": mode,
        "created_at": created.isoformat(), "deadline": deadline.isoformat(),
        "input_cutoff": input_cutoff.isoformat(),
        **input_evidence, "training_snapshot_id": config.snapshot_id,
        "run_id": manifest.run_id, "fit_month": fold.isoformat(), "model_version_id": model_version,
        "run_manifest_sha256": fit_manifest_digest,
        "prediction_revision": checkout_identity()[0],
        "source_sha256": source_hashes(source),
        "pixi_lock_sha256": digest(source.parent / "pixi.lock"),
        "quantiles": config.quantiles, "method": config.model_method, "selected_model": PRICE_MODEL,
        "quarters": [{"delivery_utc": ts.isoformat(), "prices": prices, "reference": reference_prices}
                     for ts, prices, reference_prices in forecast.select(
                         "delivery_utc",
                         pl.concat_list([f"{config.model_method}_q{q}" for q in config.quantiles]),
                         pl.concat_list([f"reference_q{q}" for q in config.quantiles]),
                     ).iter_rows()],
    }
    payload["issued_at"] = None if replay else datetime.now(timezone.utc).isoformat()
    if replay:
        _write_edition(output, payload)
        return True
    return _publish_live(output, payload, deadline, lambda reason: missed_edition(reason, input_evidence))


def read_edition(output: Path, *, publication_deadline: datetime | None = None) -> Report:
    """Validate the published edition before recording first observed availability."""
    with output.open("rb") as source:
        raw = source.read()
        state = os.fstat(source.fileno())
        if state.st_nlink != 1 or not os.path.samestat(state, output.stat()):
            raise ValueError(f"Forecast publication is unfinished or changed during read: {output}")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("status") not in ("issued", "reconstructed", "missed"):
        raise ValueError("Invalid forecast edition")
    if data["status"] == "issued":
        edition = IssuedEdition.model_validate_json(raw)
        _check_issued_times(edition, publication_deadline)
        if not _published_before(state, edition.deadline):
            raise ValueError(f"Forecast publication finished after its deadline: {output}")
        receipt = output.with_name(f"{output.name}.availability.json")
        sha256 = hashlib.sha256(raw).hexdigest()
        try:
            _write_edition(receipt, {"edition_sha256": sha256,
                                     "first_observed_at": datetime.now(timezone.utc).isoformat()})
        except FileExistsError:
            pass
        evidence = _Availability.model_validate_json(receipt.read_bytes())
        if evidence.edition_sha256 != sha256:
            raise ValueError("Availability receipt does not match the forecast edition")
        data["availability"] = evidence.model_dump(mode="json")
    return data


def validate_issued_edition(raw: bytes, *, delivery_date: date,
                            publication_deadline: datetime | None = None) -> IssuedEdition:
    """Validate live content against the requested day and the caller's publication deadline."""
    edition = IssuedEdition.model_validate_json(raw)
    if edition.delivery_date != delivery_date:
        raise ValueError("Issued forecast does not match the requested delivery date")
    _check_issued_times(edition, publication_deadline)
    return edition


def validate_reconstructed_edition(raw: bytes, *, delivery_date: date) -> ReconstructedEdition:
    """Validate a replay and its historical cutoff for the requested delivery day."""
    edition = ReconstructedEdition.model_validate_json(raw)
    if edition.delivery_date != delivery_date:
        raise ValueError("Reconstructed forecast does not match the requested delivery date")
    return edition


def validate_publication_times(edition: IssuedEdition, *, published_at: datetime,
                               first_observed_at: datetime) -> None:
    """Require a completed remote write and validated read by the expected deadline."""
    if published_at.utcoffset() is None or first_observed_at.utcoffset() is None:
        raise ValueError("Publication and first-read evidence must be timezone-aware")
    if published_at > edition.deadline:
        raise ValueError("Forecast publication finished after its deadline")
    if first_observed_at > edition.deadline:
        raise ValueError("Forecast first validated read finished after its deadline")
    if first_observed_at < max(edition.issued_at, published_at):
        raise ValueError("Forecast first validated read precedes issuance or publication")


def _check_issued_times(edition: IssuedEdition, publication_deadline: datetime | None) -> None:
    expected = _publication_deadline(market.cutoff(edition.delivery_date), publication_deadline)
    if edition.deadline != expected:
        raise ValueError("Issued forecast deadline does not match the expected publication deadline")


def _publication_deadline(information_cutoff: datetime, deadline: datetime | None) -> datetime:
    if deadline is None:
        return information_cutoff
    if deadline.utcoffset() is None:
        raise ValueError("Publication deadline must be timezone-aware")
    if deadline < information_cutoff or deadline.astimezone(BERLIN).date() != information_cutoff.astimezone(BERLIN).date():
        raise ValueError("Publication deadline must be on the issue day at or after the information cutoff")
    return deadline.astimezone(timezone.utc)


def _publish_live(output: Path, payload: Report, deadline: datetime,
                  missed: Callable[[str], Report]) -> bool:
    """Classify the edition using the filesystem time of its final release."""
    with _stage_edition(output, payload) as staged:
        if datetime.now(timezone.utc) > deadline:
            _write_edition(output, missed("deadline_passed_before_publication"))
            return False
        os.link(staged, output)
    if _published_before(output.stat(), deadline):
        return True
    with _stage_edition(output, missed("deadline_passed_during_publication")) as failure:
        os.replace(failure, output)
    return False


def _published_before(state: os.stat_result, deadline: datetime) -> bool:
    # Unlinking the staging name changes the inode's ctime and leaves the reader's
    # only link. The cutoff applies to that filesystem change, including a late unlink.
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    deadline_ns = ((deadline - epoch) // timedelta(microseconds=1)) * 1_000
    return state.st_nlink == 1 and state.st_ctime_ns < deadline_ns


def _write_edition(output: Path, payload: Report) -> None:
    with _stage_edition(output, payload) as staged:
        os.link(staged, output)


@contextmanager
def _stage_edition(output: Path, payload: Report) -> Iterator[str]:
    with NamedTemporaryFile(mode="w", dir=output.parent, delete=False) as staging:
        path = Path(staging.name)
        try:
            json.dump(payload, staging, allow_nan=False)
            staging.close()
            yield staging.name
        except BaseException:
            # An interrupted publisher must leave any provisional edition unreadable.
            if path.exists() and path.stat().st_nlink == 1:
                path.unlink()
            raise
        else:
            path.unlink(missing_ok=True)


type _Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
type _Nonempty = Annotated[str, StringConstraints(pattern=r"\S")]
type _QuantileValues = Annotated[list[FiniteFloat], Field(min_length=len(QUANTILES), max_length=len(QUANTILES))]
type _SelectedPrice = Annotated[PublishedPrice | DerivedPrice, Field(discriminator="kind")]


class QuarterForecast(BaseModel):
    """Model and reference quantiles for one physical delivery quarter."""

    model_config = ConfigDict(strict=True, extra="forbid")

    delivery_utc: AwareDatetime
    prices: _QuantileValues
    reference: _QuantileValues

    @field_validator("prices", "reference")
    @classmethod
    def check_order(cls, values: list[float]) -> list[float]:
        if any(lower > upper for lower, upper in zip(values, values[1:])):
            raise ValueError("Forecast quantiles must be nondecreasing")
        return values


class _InputManifest(BaseModel):
    """Resolved lag prices and the cutoff used to select them."""

    model_config = ConfigDict(strict=True, extra="forbid")

    policy: PolicyId
    cutoff: AwareDatetime
    prices: list[_SelectedPrice]


class _Edition(BaseModel):
    """Shared scientific output and provenance for live editions and replays."""

    model_config = ConfigDict(strict=True, extra="forbid")

    delivery_date: date
    created_at: AwareDatetime
    deadline: AwareDatetime
    input_cutoff: AwareDatetime
    training_snapshot_id: _Digest
    run_id: _Nonempty
    model_version_id: _Nonempty | None = None
    selected_model: Literal["catboost-price-lags"] | None = None
    fit_month: date
    run_manifest_sha256: _Digest
    prediction_revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
    source_sha256: Annotated[dict[_Nonempty, _Digest], Field(min_length=1)]
    pixi_lock_sha256: _Digest
    quantiles: list[FiniteFloat]
    method: str
    quarters: list[QuarterForecast]

    @model_validator(mode="after")
    def check_edition(self) -> "_Edition":
        day = self.delivery_date
        if self.fit_month != scheduled_fit_date(day):
            raise ValueError("Fit month must match the forecast delivery date")
        if self.method != MODEL_METHOD or tuple(self.quantiles) != QUANTILES:
            raise ValueError("Forecast must use the configured method and quantiles")
        intervals = [row.delivery_utc for row in self.quarters]
        require_quarters(intervals, day, day + timedelta(days=1), "Forecast")
        if intervals != sorted(intervals) or any(ts.utcoffset() != timedelta(0) for ts in intervals):
            raise ValueError("Forecast delivery quarters must be in chronological UTC order")
        return self

    def _check_inputs(self, inputs: _InputManifest) -> None:
        day = self.delivery_date
        if inputs.policy != FORECAST_POLICY.id or inputs.cutoff != self.input_cutoff:
            raise ValueError("Price evidence policy or cutoff does not match the forecast decision")
        expected = {interval for lag in required_lag_dates(day) for interval in quarters(lag, lag + timedelta(days=1))}
        if len(inputs.prices) != len(expected) or {price.interval for price in inputs.prices} != expected:
            raise ValueError("Price evidence must cover exactly the required Berlin lag quarters")
        for price in inputs.prices:
            if price.zone != "DE-LU" or price.policy_id != inputs.policy or not price.evidence:
                raise ValueError(f"Missing or inapplicable price evidence for {price.interval}")
            for row in price.evidence:
                if (not row.edition_key.strip() or row.publisher not in FORECAST_POLICY.publishers
                        or row.interval != price.interval or row.received_at > row.visible_at
                        or row.available_at > inputs.cutoff):
                    raise ValueError(f"Ineligible price evidence for {price.interval}")


class IssuedEdition(_Edition):
    """A live forecast with complete evidence capped at the information cutoff."""

    status: Literal["issued"]
    mode: Literal["live"]
    issued_at: AwareDatetime
    input_manifest: _InputManifest

    @model_validator(mode="after")
    def check_live_inputs(self) -> "IssuedEdition":
        if not self.input_cutoff <= self.created_at <= self.issued_at <= self.deadline:
            raise ValueError("Issued forecast times do not meet the delivery deadline")
        if self.input_cutoff > market.cutoff(self.delivery_date):
            raise ValueError("Issued forecast input cutoff exceeds the information cutoff")
        self._check_inputs(self.input_manifest)
        return self


class ReconstructedEdition(_Edition):
    """A forecast replay built from a frozen snapshot or historical archive."""

    status: Literal["reconstructed"]
    mode: Literal["reconstruction"]
    issued_at: None
    snapshot_id: _Digest | None = None
    input_manifest: _InputManifest | None = None

    @model_validator(mode="after")
    def check_replay_inputs(self) -> "ReconstructedEdition":
        if self.deadline != market.cutoff(self.delivery_date) or self.input_cutoff != self.deadline:
            raise ValueError("Reconstruction must use the historical information cutoff")
        if (self.snapshot_id is None) == (self.input_manifest is None):
            raise ValueError("Reconstruction requires exactly one input source")
        if self.input_manifest is not None:
            self._check_inputs(self.input_manifest)
        return self


class _Availability(BaseModel):
    """First successful read of the content identified by its digest."""

    model_config = ConfigDict(extra="forbid")
    edition_sha256: _Digest
    first_observed_at: AwareDatetime


class RunManifest(BaseModel):
    """The saved run fields needed to identify and verify a monthly fit."""

    model_config = ConfigDict(strict=True)
    run_id: _Nonempty
    artifacts: dict[str, _Digest]
    model_version_id: _Nonempty | None = None
    model_fingerprint: _Digest | None = None
    published_at: AwareDatetime | None = None
    kind: str | None = None
    fit_day: date | None = None
    training_window: TrainingWindow | None = None
    input_policy: str | None = None
    model_method: str | None = None
    fit_cutoff_utc: datetime | None = None
    training_rows: int | None = None
    expected_training_rows: int | None = None


class _SavedReference(BaseModel):
    """Serialized reference calibration with one median per local-clock quarter."""

    model_config = ConfigDict(strict=True, extra="forbid")
    medians: dict[str, FiniteFloat]
    offsets: _QuantileValues
    calibration_rows: Annotated[int, Field(gt=0)]
    excluded_rows: Annotated[int, Field(ge=0)]

    @field_validator("medians")
    @classmethod
    def validate_medians(cls, medians: dict[str, float]) -> dict[str, float]:
        if set(medians) != {str(quarter) for quarter in range(96)}:
            raise ValueError("Reference must contain exactly one median for each quarter 0–95")
        return medians

    @field_validator("offsets")
    @classmethod
    def validate_offsets(cls, offsets: list[float]) -> list[float]:
        if any(lower > upper for lower, upper in zip(offsets, offsets[1:])):
            raise ValueError("Reference quantile offsets must be nondecreasing")
        return offsets

    def to_reference(self, config: RunConfig) -> Reference:
        """Produce the domain calibration used by prediction."""
        if self.calibration_rows < config.reference_min_errors:
            raise ValueError("Reference has fewer calibration rows than the fit requires")
        return {"medians": {int(quarter): median for quarter, median in self.medians.items()},
                "offsets": self.offsets, "calibration_rows": self.calibration_rows,
                "excluded_rows": self.excluded_rows}


if __name__ == "__main__":
    main()
