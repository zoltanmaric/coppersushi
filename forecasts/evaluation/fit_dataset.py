"""Publish and verify the native fitted models consumed by one backtest."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from functools import cached_property
from hashlib import sha256
from itertools import groupby
import fcntl
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Iterator, Self

from catboost import CatBoostRegressor
from kedro.io import AbstractDataset, DatasetError, MemoryDataset
from kedro_datasets._typing import JSONPreview
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from forecasts.config import RunConfig
from forecasts.date_range import DateRange
from forecasts.inputs.input_types import Report
from forecasts.inputs.snapshot import canonical
from forecasts.model.contracts import Reference
from forecasts.model.training import model_artifact_names
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.version import version_fingerprint, version_id
from forecasts.provenance import digest


Fingerprint = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class BacktestWindow(BaseModel):
    """The training history and forecast dates assigned to one model version."""
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    training_window: TrainingWindow
    forecast_period: DateRange

    @model_validator(mode="after")
    def serves_deliveries(self) -> Self:
        if self.forecast_period.start < self.training_window.end_exclusive:
            raise ValueError("The forecast period overlaps the training window")
        return self


def build_backtest_windows(config: RunConfig) -> dict[TrainingWindow, BacktestWindow]:
    """Assign each evaluation day to its model version’s expanding training window."""
    evaluation = DateRange(start=config.evaluation_start, end_exclusive=config.end_exclusive)
    windows = {}
    for training, days in groupby(evaluation.days(), key=lambda day: required_training_window(day, config.train_start)):
        start = next(days)
        period = DateRange(start=start, end_exclusive=max(days, default=start) + timedelta(days=1))
        windows[training] = BacktestWindow(training_window=training, forecast_period=period)
    return windows



class FoldReport(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    first_delivery_day: date
    end_exclusive: date
    fit_cutoff: AwareDatetime
    training_rows: int = Field(gt=0)
    reference: Reference
    fit_failures: dict[str, str]

    def scoring_record(self) -> Report:
        return dict(first_delivery_day=self.first_delivery_day.isoformat(), end_exclusive=self.end_exclusive.isoformat(),
                    fit_cutoff=self.fit_cutoff.isoformat(), training_rows=self.training_rows,
                    reference=self.reference, fit_failures=self.fit_failures)


class FitRecord(FoldReport):
    """Provenance required before native model bytes can serve a forecast."""
    published_at: AwareDatetime | None = None
    train_start: date
    snapshot_id: Fingerprint
    config_sha256: Fingerprint
    files_sha256: dict[str, Fingerprint]

    @property
    def model_fingerprint(self) -> str:
        return version_fingerprint(self.files_sha256, self.snapshot_id, self.train_start, self.first_delivery_day,
                                   self.fit_cutoff, self.training_rows)

    @property
    def model_version_id(self) -> str:
        return version_id(self.first_delivery_day, self.model_fingerprint)

    def published_forecast_period(self, config: RunConfig) -> DateRange:
        return DateRange(start=max(config.evaluation_start, self.first_delivery_day), end_exclusive=self.end_exclusive)

    def preview_fields(self) -> Report:
        return {"model_version_id": self.model_version_id, **self.model_dump(mode="json")}

    def verify(self, plan: BacktestWindow, config: RunConfig) -> None:
        if (self.train_start != plan.training_window.start or self.first_delivery_day != plan.training_window.end_exclusive
                or self.end_exclusive != plan.forecast_period.end_exclusive or self.fit_cutoff != plan.training_window.label_cutoff_utc):
            raise ValueError(f"Fit {self.first_delivery_day} disagrees with the scheduled training window or cutoff")
        if self.config_sha256 != sha256(canonical(config.to_dict())).hexdigest() or self.snapshot_id != config.snapshot_id:
            raise ValueError(f"Fit {self.first_delivery_day} has a different training configuration or snapshot")
        if self.fit_failures or set(self.files_sha256) != set(model_artifact_names(config)):
            raise ValueError(f"Fit {self.first_delivery_day} has failures or an incomplete artifact manifest")


@dataclass(frozen=True)
class ModelFit:
    """Newly fitted CatBoost models and the number of examples used."""
    models: dict[str, CatBoostRegressor]
    training_rows: int


@dataclass(frozen=True)
class LoadedFit:
    record: FitRecord
    files: dict[str, bytes]
    forecast_period: DateRange

    @cached_property
    def models(self) -> dict[str, CatBoostRegressor]:
        """Decode each verified native model once when this fit serves predictions."""
        return {Path(name).stem: CatBoostRegressor().load_model(blob=payload)
                for name, payload in self.files.items() if name.endswith(".cbm")}

    @property
    def reference(self) -> Reference:
        return self.record.reference


@dataclass(frozen=True)
class FitBatch:
    config: RunConfig
    windows: dict[TrainingWindow, BacktestWindow]
    models: dict[TrainingWindow, ModelFit]
    references: dict[TrainingWindow, Reference]


@dataclass(frozen=True)
class FitBundle:
    config: RunConfig
    fits: dict[date, LoadedFit]

    def serving_fit(self, day: date, fold: date, model_version_id: str) -> LoadedFit:
        fit = self.fits.get(fold)
        if fit is None or not fit.forecast_period.start <= day < fit.forecast_period.end_exclusive:
            raise ValueError(f"Fit {fold} did not serve delivery day {day}")
        if model_version_id not in (fit.record.model_version_id, fit.record.model_fingerprint):
            raise ValueError(f"Issued fit identity for delivery day {day} differs from published fit {fold}")
        return fit


def select_scheduled_model_versions(bundle: FitBundle, config: RunConfig) -> FitBundle:
    """Select the verified versions serving the requested dates and retain their training configuration."""
    training_config = replace(bundle.config, evaluation_start=config.evaluation_start, end_exclusive=config.end_exclusive)
    if training_config != config:
        raise ValueError("Published fit training configuration or snapshot differs from the requested run")
    windows = {window.end_exclusive: slot for window, slot in build_backtest_windows(config).items()}
    if missing := windows.keys() - bundle.fits.keys():
        raise ValueError(f"No preserved scheduled fit for {sorted(missing)}")
    if config.evaluation_start < bundle.config.evaluation_start or config.end_exclusive > bundle.config.end_exclusive:
        raise ValueError(f"Requested deliveries [{config.evaluation_start}, {config.end_exclusive}) exceed "
                         f"the published model coverage [{bundle.config.evaluation_start}, {bundle.config.end_exclusive})")
    selected = {}
    for day, slot in windows.items():
        fit = bundle.fits[day]
        requested = slot.forecast_period
        available = fit.forecast_period
        if fit.record.first_delivery_day != day or not available.start <= requested.start < requested.end_exclusive <= available.end_exclusive:
            raise ValueError(f"Published model for {day} does not cover [{requested.start}, {requested.end_exclusive})")
        selected[day] = replace(fit, forecast_period=requested)
    return FitBundle(bundle.config, selected)



@contextmanager
def _locked(output: Path, mode: int) -> Iterator[None]:
    fd = os.open(output, os.O_RDONLY)
    try:
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


def bind_run_config(output: Path, config: RunConfig) -> None:
    """Claim an empty evaluation directory or verify its previously recorded settings."""
    output.mkdir(parents=True, exist_ok=True)
    with _locked(output, fcntl.LOCK_EX):
        recorded = output / "config.json"
        if recorded.exists():
            if RunConfig.from_dict(json.loads(recorded.read_bytes())) != config:
                raise ValueError(f"Different run settings or snapshot already bound to {output}")
            return
        if any(output.iterdir()):
            raise ValueError(f"Cannot establish the producing settings of existing files in {output}; use a fresh directory")
        with TemporaryDirectory(dir=output) as temp:
            staged = Path(temp) / "config.json"
            staged.write_bytes(canonical(config.to_dict()))
            staged.replace(recorded)


class FitBundleDataset(AbstractDataset[FitBatch, FitBundle]):
    """Own the config, fit manifest, calibrated references and native CatBoost files."""

    def __init__(self, filepath: str | Path, metadata: dict | None = None) -> None:
        self.output = Path(filepath)
        self.metadata = metadata

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.output / "fit_diagnostics.json")}

    def _exists(self) -> bool:
        return (self.output / "config.json").is_file() and (
            (self.output / "fit_diagnostics.json").is_file()
            or ((self.output / "manifest.json").is_file() and (self.output / "report.json").is_file())
        )

    def preview(self) -> JSONPreview:
        records, _ = self.read_manifest()
        return JSONPreview(json.dumps([fit.preview_fields() for fit in records]))

    def read_manifest(self) -> tuple[list[FitRecord], RunConfig]:
        """Read the recorded windows and fingerprints without loading the models they describe."""
        with _locked(self.output, fcntl.LOCK_SH):
            return self._manifest()

    def _manifest(self) -> tuple[list[FitRecord], RunConfig]:
        config = RunConfig.from_dict(json.loads((self.output / "config.json").read_bytes()))
        records_path = self.output / "fit_diagnostics.json"
        records = json.loads(records_path.read_bytes()) if records_path.exists() else None
        if records is None or (isinstance(records, list) and records and all("config_sha256" not in r for r in records)):
            records = _verified_legacy_records(self.output, records, config)
        typed = TypeAdapter(list[FitRecord]).validate_json(json.dumps(records), strict=True)
        plans = {window.end_exclusive: slot for window, slot in build_backtest_windows(config).items()}
        if [r.first_delivery_day for r in typed] != list(plans):
            raise ValueError("Published fit dates disagree with the configured windows")
        for record in typed:
            record.verify(plans[record.first_delivery_day], config)
        return typed, config

    def load(self) -> FitBundle:
        with _locked(self.output, fcntl.LOCK_SH):
            return self._load_verified()

    def _load_verified(self) -> FitBundle:
        records, config = self._manifest()
        fits = {}
        for record in records:
            directory = self.output / "models" / record.first_delivery_day.isoformat()
            files = {name: (directory / name).read_bytes() for name in model_artifact_names(config)}
            for name, payload in files.items():
                if sha256(payload).hexdigest() != record.files_sha256[name]:
                    raise ValueError(f"Fit {record.first_delivery_day} checksum mismatch: {name}")
            reference = TypeAdapter(Reference).validate_json(files["reference.json"], strict=True)
            if reference != record.reference or json.loads(files["failures.json"]) != {}:
                raise ValueError(f"Fit {record.first_delivery_day} reference or failures disagree with its manifest")
            fits[record.first_delivery_day] = LoadedFit(record, files, record.published_forecast_period(config))
        return FitBundle(config, fits)

    def save(self, data: FitBatch) -> None:
        self.publish(data)

    def publish(self, data: FitBatch) -> FitBundle:
        """Publish the batch and read back its verified bytes before releasing the writer lock."""
        bind_run_config(self.output, data.config)
        with TemporaryDirectory(dir=self.output) as temp:
            staging = Path(temp)
            source_config = canonical(data.config.to_dict())
            expected = build_backtest_windows(data.config)
            if data.windows != expected or not (expected.keys() == data.models.keys() == data.references.keys()):
                raise ValueError("Published fits must cover the configured backtest windows")
            records = []
            for window, plan in data.windows.items():
                day = window.end_exclusive
                model = data.models[window]
                directory = staging / "models" / day.isoformat()
                directory.mkdir(parents=True)
                if model.models.keys() != data.config.features.keys():
                    raise ValueError(f"Missing or unexpected trained model for {day}")
                for name, trained in model.models.items():
                    trained.save_model(str(directory / f"{name}.cbm"))
                (directory / "reference.json").write_bytes(canonical(data.references[window]))
                (directory / "failures.json").write_bytes(b"{}")
                training_rows = model.training_rows
                records.append(FitRecord(published_at=datetime.now(UTC), train_start=plan.training_window.start, first_delivery_day=day,
                    end_exclusive=plan.forecast_period.end_exclusive, fit_cutoff=plan.training_window.label_cutoff_utc,
                    snapshot_id=data.config.snapshot_id, config_sha256=sha256(source_config).hexdigest(),
                    training_rows=training_rows, reference=data.references[window], fit_failures={},
                    files_sha256={name: digest(directory / name) for name in model_artifact_names(data.config)}))
            (staging / "fit_diagnostics.json").write_bytes(TypeAdapter(list[FitRecord]).dump_json(records, indent=2))
            with _locked(self.output, fcntl.LOCK_EX):
                return self._install(staging)

    def _install(self, staging: Path) -> FitBundle:
        """Replace the model files and their manifest together, rolling back a failed replacement."""
        backups, installed = {}, []
        try:
            for name in ("models", "fit_diagnostics.json"):
                dest = self.output / name
                if dest.exists():
                    backup = staging / f"previous-{name}"
                    dest.rename(backup)
                    backups[dest] = backup
                (staging / name).rename(dest)
                installed.append(dest)
            return self._load_verified()
        except BaseException:
            for dest in reversed(installed):
                dest.rename(staging / dest.name)
            for dest, backup in backups.items():
                backup.rename(dest)
            raise


def _verified_legacy_records(output: Path, records: list[dict] | None, config: RunConfig) -> list[dict]:
    """Recover older provenance only when the tracked run hashed the config, fold report and fit files."""
    manifest_path = output / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Legacy fit has no tracked manifest binding its configuration and model files")
    tracked = json.loads(manifest_path.read_bytes())
    hashes = tracked["artifacts"]
    proof = "fit_diagnostics.json" if records is not None else "report.json"
    for name in ("config.json", proof):
        if hashes.get(name) != digest(output / name):
            raise ValueError(f"Legacy fit checksum mismatch: {name}")
    if RunConfig.from_dict(tracked["config"]) != config:
        raise ValueError("Legacy tracked fit configuration differs from config.json")
    if records is None:
        records = json.loads((output / proof).read_bytes())["folds"]
    upgraded = []
    for row in records:
        day = date.fromisoformat(row["first_delivery_day"])
        files = {name: hashes.get(f"models/{day.isoformat()}/{name}") for name in model_artifact_names(config)}
        if row.get("files_sha256", files) != files or None in files.values():
            raise ValueError(f"Legacy fit {day} lacks consistent tracked artifact hashes")
        upgraded.append({**row, "train_start": config.train_start.isoformat(), "snapshot_id": config.snapshot_id,
                         "config_sha256": sha256(canonical(config.to_dict())).hexdigest(), "files_sha256": files})
    return upgraded


class FitComponent(StrEnum):
    PUBLISHED_MODEL_VERSIONS = "published_model_versions"
    BACKTEST_WINDOWS = "backtest_windows"
    PRICE_MODELS = "price_models"
    SEASONAL_REFERENCES = "seasonal_references"
    SCHEDULED_FITS = "scheduled_model_versions"


class FitComponentDataset(MemoryDataset):
    """Pass the original runtime value and preview its evidence from the last published fit bundle."""

    def __init__(self, filepath: str | Path, component: str, metadata: dict | None = None) -> None:
        super().__init__(copy_mode="assign", metadata=metadata)
        self.bundle = FitBundleDataset(filepath)
        self.component = FitComponent(component)

    def preview(self) -> JSONPreview:
        if self.component == FitComponent.PUBLISHED_MODEL_VERSIONS:
            if self.exists():
                pinned: FitBundle = self.load()
                return JSONPreview(json.dumps([fit.record.preview_fields() for fit in pinned.fits.values()]))
            return self.bundle.preview()
        records, config = self.bundle.read_manifest()
        rows = {}
        for fit in records:
            day = fit.first_delivery_day
            record = fit.model_dump(mode="json")
            match self.component:
                case FitComponent.BACKTEST_WINDOWS:
                    value = {"train_start": record["train_start"], "train_end_exclusive": day.isoformat(),
                             "actuals_cutoff_utc": record["fit_cutoff"],
                             "forecast_start": fit.published_forecast_period(config).start.isoformat(),
                             "forecast_end_exclusive": record["end_exclusive"]}
                case FitComponent.PRICE_MODELS:
                    value = {"training_rows": record["training_rows"], "models_sha256": {
                        f"{name}.cbm": fit.files_sha256[f"{name}.cbm"] for name in config.features}}
                case FitComponent.SEASONAL_REFERENCES:
                    value = record["reference"]
                case FitComponent.SCHEDULED_FITS:
                    value = {"model_version_id": fit.model_version_id, "forecast_start": fit.published_forecast_period(config).start.isoformat(),
                             "forecast_end_exclusive": record["end_exclusive"], "files_sha256": record["files_sha256"]}
            rows[day.isoformat()] = value
        return JSONPreview(json.dumps(rows))
