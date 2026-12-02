"""Polars table previews for the Kedro-Viz metadata panel."""
from dataclasses import replace
from datetime import UTC, date, datetime
import json
from tempfile import TemporaryDirectory
import logging
import os

import pyarrow as arrow
import pyarrow.parquet as pq
import polars as pl
from pathlib import Path, PurePosixPath

from catboost import CatBoostRegressor
from pandera.typing.polars import DataFrame
from forecasts.config import RunConfig
from forecasts.training.fit_records import Fingerprint
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions, price_revisions_sha256, read_prices
from forecasts.model.feature_evidence import feature_metadata, read_feature_artifact, verify_saved_features
from forecasts.model.tables import Features
from forecasts.inputs.snapshot import read_local, read_manifest
from forecasts.provenance import digest
from forecasts.run_directory import bind_run_config
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.version import PRICE_MODEL, SEASONAL_MODEL, version_fingerprint, version_id
from forecasts.market import quarters
from forecasts.model.contracts import Reference
from pydantic import TypeAdapter, ValidationError
from forecasts.training.fit import ModelFit, model_artifact_names, read_model_files, save_models
from forecasts.training.fit import PublishedFit as PublishedFit
from kedro.io import AbstractDataset, AbstractVersionedDataset, DatasetError, MemoryDataset, Version
from kedro_datasets._typing import JSONPreview, TablePreview
from kedro_datasets.partitions import PartitionedDataset
from kedro_datasets.polars import EagerPolarsDataset


class RunConfigDataset(AbstractDataset[RunConfig, RunConfig]):
    """Read the forecast configuration at the catalog boundary."""

    def __init__(self, filepath: str) -> None:
        self.filepath = Path(filepath)

    def load(self) -> RunConfig:
        return RunConfig.from_dict(json.loads(self.filepath.read_bytes()))

    def save(self, data: RunConfig) -> None:
        raise DatasetError("The forecast configuration is read-only")

    def preview(self) -> JSONPreview:
        return JSONPreview(json.dumps(self.load().to_dict()))

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.filepath)}


def _verified_snapshot(directory: Path, config: RunConfig) -> tuple[Report, dict[str, arrow.Table]]:
    manifest, tables = read_local(directory)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise DatasetError("Forecast requires its configured input snapshot")
    return manifest, tables


class VerifiedPriceSnapshot(AbstractDataset[DataFrame[PriceVersions], DataFrame[PriceVersions]]):
    """Use the verified local backtest snapshot selected by the run config."""

    def __init__(self, filepath: str, config_path: str) -> None:
        self.directory = Path(filepath)
        self.config = RunConfigDataset(config_path)

    def load(self) -> DataFrame[PriceVersions]:
        _, tables = _verified_snapshot(self.directory, self.config.load())
        return read_prices(tables["prices"])

    def save(self, data: DataFrame[PriceVersions]) -> None:
        raise DatasetError("A verified input snapshot is read-only")

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.directory / "prices.parquet")}

    def preview(self, nrows: int = 100) -> TablePreview:
        return preview_rows(self.load().head(nrows))

    def _exists(self) -> bool:
        return (self.directory / "prices.parquet").is_file() and (self.directory / "manifest.json").is_file()

    def parquet_stats(self) -> dict[str, int]:
        return _parquet_stats(self.directory / "prices.parquet")


def preview_rows(sample: pl.DataFrame) -> TablePreview:
    headers = [f'{name} · {dtype}' for name, dtype in sample.schema.items()]
    return TablePreview({'index': list(range(sample.height)), 'columns': headers,
                         'data': [list(row) for row in sample.iter_rows()]})


def _parquet_stats(path: Path) -> dict[str, int]:
    with path.open("rb") as source:
        footer = pq.read_metadata(source)
        return {"rows": footer.num_rows, "columns": len(footer.schema.to_arrow_schema()),
                "file_size": os.fstat(source.fileno()).st_size}


class SnapshotJSONHandoff(MemoryDataset):
    """Pass the typed value to Kedro and preview its saved JSON in a later Viz process."""

    def __init__(self, filepath: str, config_path: str) -> None:
        super().__init__(copy_mode="assign")
        self.directory = Path(filepath)
        self.config = RunConfigDataset(config_path)

    def preview(self) -> JSONPreview:
        manifest, _ = _verified_snapshot(self.directory, self.config.load())
        return JSONPreview(json.dumps(manifest))


class SnapshotPriceHandoff(MemoryDataset):
    """Pass verified prices to Kedro and preview rows from the bound run's snapshot."""

    def __init__(self, filepath: str, config_path: str) -> None:
        super().__init__(copy_mode="assign")
        self.snapshot = VerifiedPriceSnapshot(filepath, config_path)

    def preview(self, nrows: int = 100) -> TablePreview:
        return self.snapshot.preview(nrows)


class FitPartitionedTable(PartitionedDataset):
    """Local Parquet tables keyed by the fit's effective delivery date."""

    def _parquet_files(self) -> list[Path]:
        files = sorted(Path(self._path).glob("*.parquet"))
        if not files:
            raise DatasetError(f"No fit partitions found in {self._path}")
        return files

    def preview(self, nrows: int = 100) -> TablePreview:
        """Sample the latest fit, identifying its partition beside the stored row values."""
        latest = self._parquet_files()[-1]
        sample = pl.read_parquet(latest, n_rows=nrows)
        return preview_rows(sample.select(pl.lit(date.fromisoformat(latest.stem)).alias("fit_partition"), pl.all()))

    def parquet_stats(self) -> dict[str, int]:
        partitions = [_parquet_stats(path) for path in self._parquet_files()]
        columns, = {part["columns"] for part in partitions}
        return {"rows": sum(part["rows"] for part in partitions), "columns": columns,
                "file_size": sum(part["file_size"] for part in partitions)}


class PriceTable(EagerPolarsDataset):
    """Preserve null timestamps as JSON null when previewing a price revision."""

    def load(self) -> pl.DataFrame:
        frame = super().load()
        if "fit_id" in frame.columns and "model_version_id" not in frame.columns:
            frame = frame.rename({"fit_id": "model_version_id"})
            if "selected_model" in frame.columns:
                frame = frame.with_columns(pl.col("selected_model").replace(
                    {"prices": PRICE_MODEL, "reference": SEASONAL_MODEL}))
        return frame

    def parquet_stats(self) -> dict[str, int]:
        return _parquet_stats(Path(self._get_load_path()))

    def preview(self, nrows: int = 100) -> TablePreview:
        return preview_rows(self.load().head(nrows))



class BacktestFeatureTable(PriceTable):
    """Seal feature values and source revisions together when the feature pipeline writes its output."""

    def __init__(self, *, filepath: str, snapshot_path: str, file_format: str, metadata: dict | None = None,
                 config_path: str | None = None) -> None:
        super().__init__(filepath=filepath, file_format=file_format, metadata=metadata)
        self.file = Path(filepath)
        self.snapshot = VerifiedPriceSnapshot(snapshot_path, str(self.file.parent / "config.json"))
        self.write_config = RunConfigDataset(config_path) if config_path else self.snapshot.config
        self.reader_prices: DataFrame[PriceVersions] | None = None
        self.expect_pipeline_features = False

    def prices(self) -> DataFrame[PriceVersions]:
        return self.snapshot.load() if self.reader_prices is None else self.reader_prices

    def save(self, data: pl.DataFrame) -> None:
        from_producer = self.expect_pipeline_features
        self.expect_pipeline_features = False
        config = self.write_config.load()
        bind_run_config(self.file.parent, config)
        prices = self.prices()
        rows = Features.validate(data)
        if not from_producer:
            verify_saved_features(rows, prices, config, self.file)
        fields = feature_metadata(rows, price_revisions_sha256(prices), config)
        with TemporaryDirectory(dir=self.file.parent) as temp:
            staged = Path(temp) / self.file.name
            rows.write_parquet(staged, metadata=fields)
            staged.replace(self.file)

    def load(self) -> DataFrame[Features]:
        return read_feature_artifact(self.file.read_bytes(), self.prices(), self.snapshot.config.load(), self.file)


class StandaloneFitSelection:
    """Resolve the selected immutable bundle for this delivery date and forecast configuration."""

    def __init__(self, filepath: str, delivery_date: str, config_path: str, snapshot_path: str,
                 filename: str, fit_version: str | None) -> None:
        self.store = Path(filepath)
        self.snapshot = Path(snapshot_path)
        self.forecast = Path(filename)
        self.day = date.fromisoformat(delivery_date)
        self.config = RunConfigDataset(config_path)
        self.version = fit_version

    def verify_prices(self, manifest: Report, config: RunConfig, snapshot: Report) -> None:
        if snapshot["snapshot_id"] != config.snapshot_id:
            raise DatasetError("Published fit requires its configured input snapshot")
        expected = manifest.get("training_prices_sha256")
        if expected is None:
            # Legacy standalone fits always decoded the original registered archive.
            audit = Path(__file__).resolve().parent / "source_audit/verified-snapshot.json"
            expected = json.loads(audit.read_bytes())["snapshot"]["tables"]["prices"]["sha256"]
        if snapshot["files"]["prices"]["sha256"] != expected:
            raise DatasetError("Published fit training prices differ from the verified snapshot")

    def issued_fit_id(self) -> str:
        if not self.forecast.is_file():
            raise FileNotFoundError(f"No forecast for {self.day}. Set FORECAST_PUBLISHED_FIT to inspect a trained fit.")
        column = "model_version_id" if "model_version_id" in pl.read_parquet_schema(self.forecast) else "fit_id"
        ids = pl.read_parquet(self.forecast, columns=[column])[column].unique()
        if len(ids) != 1 or not isinstance(version := ids.item(), str):
            raise DatasetError(f"Expected one issuing fit ID in {self.forecast}")
        return version

    def bundle(self) -> Path:
        version = self.issued_fit_id() if self.version is None else self.version
        if not version or version in {".", ".."} or Path(version).name != version:
            raise DatasetError("A published fit version must be one catalog version name")
        path = self.version_path(version)
        manifest = json.loads((path / "manifest.json").read_bytes())
        config = self.config.load()
        saved = RunConfig.from_dict(manifest["config"])
        window = required_training_window(self.day, config.train_start)
        if _fit_window(manifest, saved) != window or replace(
            saved, evaluation_start=config.evaluation_start, end_exclusive=config.end_exclusive
        ) != config:
            raise DatasetError(f"Published fit {version} does not match the requested training window or configuration for {self.day}")
        self.verify_prices(manifest, saved, read_manifest(self.snapshot))
        return path

    def version_path(self, version: str) -> Path:
        if not version or version in {".", ".."} or Path(version).name != version:
            raise DatasetError("A published fit version must be one catalog version name")
        path = self.store / version / self.store.name
        if "-de-lu-day-ahead-" not in version:
            return path
        direct = path.is_dir()
        candidates = [path / "manifest.json"] if direct else sorted(self.store.glob(f"*/{self.store.name}/manifest.json"))
        matches = []
        for candidate in candidates:
            manifest = json.loads(candidate.read_bytes())
            if manifest.get("model_version_id", version) != version:
                continue
            config = RunConfig.from_dict(manifest["config"])
            identifier, fingerprint = _standalone_identity(candidate.parent, manifest, config)
            if identifier == version and fingerprint is not None:
                matches.append((fingerprint, candidate.parent))
        if not matches or len({fingerprint for fingerprint, _ in matches}) != 1:
            raise DatasetError(f"Unknown or ambiguous model version {version}")
        selected = matches[0][1]
        manifest = json.loads((selected / "manifest.json").read_bytes())
        _verify_fit_artifacts(selected, manifest, RunConfig.from_dict(manifest["config"]))
        return selected


def _fit_window(manifest: dict, config: RunConfig) -> TrainingWindow:
    if "training_window" in manifest:
        return TrainingWindow.model_validate_json(json.dumps(manifest["training_window"]))
    return TrainingWindow(start=config.train_start, end_exclusive=date.fromisoformat(manifest["fit_day"]))


def _standalone_identity(path: Path, manifest: Report, config: RunConfig) -> tuple[str, str | None]:
    """Recover a checksummed version; early unchecksummed bundles have only their catalog key."""
    if "files_sha256" not in manifest:
        return path.parent.name, None
    window = _fit_window(manifest, config)
    rows = manifest.get("training_rows")
    if rows is None:
        # The standalone trainer requires one example per physical interval in the saved window.
        rows = sum(1 for _ in quarters(window.start, window.end_exclusive))
    fingerprint = version_fingerprint(manifest["files_sha256"], config.snapshot_id, window.start,
                                      window.end_exclusive, window.label_cutoff_utc, rows)
    return version_id(window.end_exclusive, fingerprint), fingerprint


def _verify_fit_artifacts(path: Path, manifest: Report, config: RunConfig) -> None:
    if "schema_version" not in manifest and "files_sha256" not in manifest:
        return
    fit_id = path.parent.name
    if manifest.get("schema_version") != 1:
        raise DatasetError(f"Unknown standalone fit manifest version for {fit_id}")
    try:
        hashes = TypeAdapter(dict[str, Fingerprint]).validate_python(manifest.get("files_sha256"), strict=True)
    except ValidationError as error:
        raise DatasetError(f"Invalid artifact checksums for published fit {fit_id}") from error
    if set(hashes) != set(model_artifact_names(config)):
        raise DatasetError(f"Incomplete artifact manifest for published fit {fit_id}")
    for name, expected in hashes.items():
        artifact = path / name
        if not artifact.is_file():
            raise DatasetError(f"Published fit {fit_id} is missing {name}")
        if digest(artifact) != expected:
            raise DatasetError(f"Published fit {fit_id}: checksum mismatch for {name}")

    if "model_version_id" in manifest or "model_fingerprint" in manifest:
        identifier, fingerprint = _standalone_identity(path, manifest, config)
        if manifest.get("model_fingerprint") != fingerprint or manifest.get("model_version_id") != identifier:
            raise DatasetError(f"Invalid model version identity in {path}")


class SnapshotBoundTable(PriceTable):
    """Keep the producing snapshot in the Parquet footer so selective reruns verify retained inputs."""

    def __init__(self, filepath: str, file_format: str, config_path: str, metadata: dict,
                 version: Version | None = None) -> None:
        super().__init__(filepath=filepath, file_format=file_format, version=version, metadata=metadata)
        self.run_config = RunConfigDataset(config_path)

    def _provenance(self) -> dict[str, str]:
        return {"forecast.snapshot_id": self.run_config.load().snapshot_id}

    def save(self, data: pl.DataFrame) -> None:
        path = Path(self._get_save_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / path.name
            data.write_parquet(staged, metadata=self._provenance())
            if self._version:
                # A session's published version is immutable, including if two writers race.
                os.link(staged, path)
            else:
                staged.replace(path)

    def _check_footer(self, metadata: pq.FileMetaData, path: Path) -> None:
        fields = metadata.metadata or {}
        for name, value in self._provenance().items():
            if fields.get(name.encode()) != value.encode():
                raise DatasetError(f"Retained {path.name} does not match {name}={value}; regenerate its producer")

    def load(self) -> pl.DataFrame:
        path = Path(self._get_load_path())
        with path.open("rb") as source:
            self._check_footer(pq.read_metadata(source), path)
            source.seek(0)
            return pl.read_parquet(source)

    def parquet_stats(self) -> dict[str, int]:
        path = Path(self._get_load_path())
        self._check_footer(pq.read_metadata(path), path)
        return super().parquet_stats()


class DeliveryFeatureTable(SnapshotBoundTable):
    """Retained delivery inputs must satisfy the coverage policy requested for this run."""

    def __init__(self, filepath: str, file_format: str, config_path: str, metadata: dict, require_complete: bool) -> None:
        super().__init__(filepath, file_format, config_path, metadata)
        if type(require_complete) is not bool:
            raise ValueError("require_complete must be a boolean")
        self.require_complete = require_complete

    def _provenance(self) -> dict[str, str]:
        return {**super()._provenance(), "forecast.require_complete": json.dumps(self.require_complete)}


class StandaloneTrainingTable(SnapshotBoundTable):
    """Preview the Parquet partition saved under the selected training session's native Kedro version."""

    def __init__(self, filepath: str, file_format: str, version: Version, selection: dict, metadata: dict) -> None:
        super().__init__(filepath=filepath, file_format=file_format, version=version, metadata=metadata,
                         config_path=selection["config_path"])
        self.selection = StandaloneFitSelection(**selection)

    def _provenance(self) -> dict[str, str]:
        config = self.run_config.load()
        window = required_training_window(self.selection.day, config.train_start)
        return {"forecast.snapshot_id": config.snapshot_id, "training.start": window.start.isoformat(),
                "training.end_exclusive": window.end_exclusive.isoformat()}

    def resolve_load_version(self) -> str | None:
        # A concurrent trainer may already have saved a newer table.
        if self._version and not self._version.load and self._version.save:
            own = self._version.save
            if Path(self._get_versioned_path(own)).is_file():
                return own
        return super().resolve_load_version()

    def retain_input(self) -> None:
        """Link the exact retained input of a selective trainer into its new fit version."""
        if not self._version or not self._version.save:
            raise DatasetError("Publishing a fit requires a training table save version")
        source = Path(self._get_load_path())
        target = Path(self._get_versioned_path(self._version.save))
        if source == target:
            return
        self._check_footer(pq.read_metadata(source), source)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, target)

    def _inspection_path(self) -> Path:
        return Path(self._get_versioned_path(self.selection.bundle().parent.name))

    def preview(self, nrows: int = 100) -> TablePreview:
        return preview_rows(pl.read_parquet(self._inspection_path(), n_rows=nrows))

    def parquet_stats(self) -> dict[str, int]:
        try:
            return _parquet_stats(self._inspection_path())
        except FileNotFoundError:
            return {}


class StandaloneFitComponent(MemoryDataset):
    """Preview the corresponding saved component of the immutable trained fit."""

    def __init__(self, selection: dict, component: str) -> None:
        super().__init__(copy_mode="assign")
        self.selection = StandaloneFitSelection(**selection)
        self.component = component

    def preview(self) -> JSONPreview:
        path = self.selection.bundle()
        manifest = json.loads((path / "manifest.json").read_bytes())
        config = RunConfig.from_dict(manifest["config"])
        _verify_fit_artifacts(path, manifest, config)
        if self.component == "training_window":
            value = _fit_window(manifest, config).model_dump(mode="json")
        elif self.component == "seasonal_reference":
            value = json.loads((path / "reference.json").read_bytes())
        elif self.component == "fitted_models":
            value = {file.name: {"bytes": file.stat().st_size, "sha256": digest(file)} for file in sorted(path.glob("*.cbm"))}
        else:
            raise ValueError(f"Unknown saved fit component: {self.component}")
        return JSONPreview(json.dumps({"model_version_id": _standalone_identity(path, manifest, config)[0], self.component: value}))


class StandaloneForecastTable(PriceTable):
    """Display an issued forecast only beside the same training evidence."""

    def __init__(self, filepath: str, file_format: str, selection: dict, metadata: dict) -> None:
        super().__init__(filepath=filepath, file_format=file_format, metadata=metadata)
        self.selection = StandaloneFitSelection(**selection)

    def _fit_ids(self) -> tuple[str, str]:
        path = self.selection.bundle()
        manifest = json.loads((path / "manifest.json").read_bytes())
        issued = self.selection.issued_fit_id()
        if issued == path.parent.name:
            return issued, issued
        config = RunConfig.from_dict(manifest["config"])
        return issued, _standalone_identity(path, manifest, config)[0]

    def preview(self, nrows: int = 100) -> TablePreview:
        issued, selected = self._fit_ids()
        if issued != selected:
            return TablePreview({"index": [0], "columns": ["Issued fit", "Selected fit"], "data": [[issued, selected]]})
        return super().preview(nrows)

    def parquet_stats(self) -> dict[str, int]:
        try:
            issued, selected = self._fit_ids()
        except FileNotFoundError:
            return {}
        return super().parquet_stats() if issued == selected else {}


class PublishedFitDataset(AbstractVersionedDataset[ModelFit, PublishedFit]):
    def __init__(self, filepath: str, version: Version, selection: dict, metadata: dict | None = None) -> None:
        self.selection = StandaloneFitSelection(**selection)
        self.metadata = metadata
        super().__init__(PurePosixPath(filepath), version)
        self.published_path: Path | None = None

    def load(self) -> PublishedFit:
        if self.published_path is not None:
            path = self.published_path
        elif self._version and self._version.load:
            path = self.selection.version_path(self._version.load)
        else:
            raise DatasetError("Select the trained fit with --load-versions published_model_version:<model_version_id>")
        manifest = json.loads((path / "manifest.json").read_bytes())
        config = RunConfig.from_dict(manifest["config"])
        snapshot, _ = _verified_snapshot(self.selection.snapshot, config)
        self.selection.verify_prices(manifest, config, snapshot)
        window = _fit_window(manifest, config)
        _verify_fit_artifacts(path, manifest, config)
        models = read_model_files(path, config.features.keys())
        reference = TypeAdapter(Reference).validate_json((path / "reference.json").read_bytes())
        return PublishedFit(models, reference, window, config, _standalone_identity(path, manifest, config)[0])

    def save(self, data: ModelFit) -> None:
        snapshot, _ = _verified_snapshot(self.selection.snapshot, data.config)
        path = Path(self._get_save_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            staging = Path(tmp) / "bundle"
            save_models(staging, data.models)
            (staging / "reference.json").write_text(json.dumps(data.reference))
            hashes = {name: digest(staging / name) for name in model_artifact_names(data.config)}
            training_rows = sum(1 for _ in quarters(data.window.start, data.window.end_exclusive))
            fingerprint = version_fingerprint(hashes, data.config.snapshot_id, data.window.start,
                                              data.window.end_exclusive, data.window.label_cutoff_utc, training_rows)
            (staging / "manifest.json").write_text(json.dumps(
                {"schema_version": 1, "training_window": data.window.model_dump(mode="json"),
                 "config": data.config.to_dict(), "training_prices_sha256": snapshot["files"]["prices"]["sha256"],
                 "training_rows": training_rows, "published_at": datetime.now(UTC).isoformat(),
                 "model_fingerprint": fingerprint,
                 "model_version_id": version_id(data.window.end_exclusive, fingerprint), "files_sha256": hashes}))
            staging.rename(path)
        self.published_path = path
        logging.getLogger(__name__).info("Published model version %s", version_id(data.window.end_exclusive, fingerprint))

    def _bundle_files(self) -> tuple[Path, dict[str, int]]:
        path = self.published_path or self.selection.bundle()
        return path, {file.name: file.stat().st_size for file in sorted(path.iterdir()) if file.is_file()}

    def bundle_stats(self) -> dict[str, int]:
        _, files = self._bundle_files()
        return {"file_size": sum(files.values())}

    def preview(self) -> JSONPreview:
        """Show the catalog version and its saved evidence without loading model binaries."""
        path, files = self._bundle_files()
        manifest = json.loads((path / "manifest.json").read_bytes())
        config = RunConfig.from_dict(manifest["config"])
        _verify_fit_artifacts(path, manifest, config)
        return JSONPreview(json.dumps({
            "model_version_id": _standalone_identity(path, manifest, config)[0],
            "training_window": manifest.get("training_window") or {
                "start": manifest["config"]["train_start"], "end_exclusive": manifest["fit_day"]},
            "files_bytes": files,
            "published_at": manifest.get("published_at"),
            **({"files_sha256": manifest["files_sha256"]} if "files_sha256" in manifest else {}),
            "config": manifest["config"],
            **({"training_prices_sha256": manifest["training_prices_sha256"]} if "training_prices_sha256" in manifest else {}),
            "reference": json.loads((path / "reference.json").read_bytes()),
            "failures": json.loads((path / "failures.json").read_bytes()),
        }))

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self._filepath), "version": str(self._version)}
