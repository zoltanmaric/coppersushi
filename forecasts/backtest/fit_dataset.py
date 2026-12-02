"""Verify the model versions saved by one backtest."""
from datetime import date
from hashlib import sha256
import fcntl
import json
from pathlib import Path

from kedro.io import AbstractDataset, DatasetError
from kedro_datasets._typing import JSONPreview
from pydantic import TypeAdapter

from forecasts.backtest.windows import BacktestWindow, build_backtest_windows
from forecasts.config import RunConfig
from forecasts.inputs.snapshot import canonical
from forecasts.model.contracts import Reference
from forecasts.provenance import digest
from forecasts.run_directory import lock_run_directory
from forecasts.training.fit import model_artifact_names
from forecasts.training.fit_records import FitBundle, FitRecord, LoadedFit


class FitBundleDataset(AbstractDataset[FitBundle, FitBundle]):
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

    def save(self, data: FitBundle) -> None:
        raise DatasetError("Saved model versions are read-only")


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


def _verify_record(record: FitRecord, plan: BacktestWindow, config: RunConfig) -> None:
    if (record.train_start != plan.training_window.start or record.first_delivery_day != plan.training_window.end_exclusive
            or record.end_exclusive != plan.forecast_period.end_exclusive or record.fit_cutoff != plan.training_window.label_cutoff_utc):
        raise ValueError(f"Fit {record.first_delivery_day} disagrees with the scheduled training window or cutoff")
    if record.config_sha256 != sha256(canonical(config.to_dict())).hexdigest() or record.snapshot_id != config.snapshot_id:
        raise ValueError(f"Fit {record.first_delivery_day} has a different training configuration or snapshot")
    if record.fit_failures or set(record.files_sha256) != set(model_artifact_names(config)):
        raise ValueError(f"Fit {record.first_delivery_day} has failures or an incomplete artifact manifest")
