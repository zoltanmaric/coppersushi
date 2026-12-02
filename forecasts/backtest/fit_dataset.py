"""Publish and verify the native fitted models consumed by one backtest."""
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from hashlib import sha256
import fcntl
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from catboost import CatBoostRegressor
from kedro.io import AbstractDataset, DatasetError, MemoryDataset
from kedro_datasets._typing import JSONPreview
from pydantic import TypeAdapter

from forecasts.backtest.windows import BacktestWindow, build_backtest_windows
from forecasts.config import RunConfig
from forecasts.inputs.snapshot import canonical
from forecasts.model.contracts import Reference
from forecasts.model.window import TrainingWindow
from forecasts.provenance import digest
from forecasts.run_directory import bind_run_config, lock_run_directory
from forecasts.training.fit import model_artifact_names
from forecasts.training.fit_records import FitBundle, FitRecord, LoadedFit


@dataclass(frozen=True)
class ModelFit:
    """Newly fitted CatBoost models and the number of examples used."""
    models: dict[str, CatBoostRegressor]
    training_rows: int


@dataclass(frozen=True)
class FitBatch:
    config: RunConfig
    windows: dict[TrainingWindow, BacktestWindow]
    models: dict[TrainingWindow, ModelFit]
    references: dict[TrainingWindow, Reference]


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
        with lock_run_directory(self.output, fcntl.LOCK_SH):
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
            _verify_record(record, plans[record.first_delivery_day], config)
        return typed, config

    def load(self) -> FitBundle:
        with lock_run_directory(self.output, fcntl.LOCK_SH):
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
            with lock_run_directory(self.output, fcntl.LOCK_EX):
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


def _verify_record(record: FitRecord, plan: BacktestWindow, config: RunConfig) -> None:
    if (record.train_start != plan.training_window.start or record.first_delivery_day != plan.training_window.end_exclusive
            or record.end_exclusive != plan.forecast_period.end_exclusive or record.fit_cutoff != plan.training_window.label_cutoff_utc):
        raise ValueError(f"Fit {record.first_delivery_day} disagrees with the scheduled training window or cutoff")
    if record.config_sha256 != sha256(canonical(config.to_dict())).hexdigest() or record.snapshot_id != config.snapshot_id:
        raise ValueError(f"Fit {record.first_delivery_day} has a different training configuration or snapshot")
    if record.fit_failures or set(record.files_sha256) != set(model_artifact_names(config)):
        raise ValueError(f"Fit {record.first_delivery_day} has failures or an incomplete artifact manifest")
