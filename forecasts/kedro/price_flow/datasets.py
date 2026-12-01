"""Polars table previews for the Kedro-Viz metadata panel."""
from dataclasses import dataclass, replace
from datetime import date
from io import BytesIO
import json
from tempfile import TemporaryDirectory
import logging
import os

import pyarrow.parquet as pq
import polars as pl
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from catboost import CatBoostRegressor
from pandera.typing.polars import DataFrame
from forecasts.config import RunConfig
from forecasts.inputs.prices import PriceVersions, read_prices
from forecasts.inputs.snapshot import read_local
from forecasts.provenance import digest
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.contracts import Reference
from pydantic import TypeAdapter
from forecasts.model.training import ModelFit, read_model_files, save_models
from kedro.io import AbstractDataset, AbstractVersionedDataset, DatasetError, MemoryDataset, Version
from forecasts.inputs.sources import BASELINE_INPUTS, SmardArchive
from kedro_datasets._typing import JSONPreview, TablePreview
from kedro_datasets.json import JSONDataset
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


class VerifiedPriceSnapshot(AbstractDataset[DataFrame[PriceVersions], DataFrame[PriceVersions]]):
    """Use the verified local backtest snapshot selected by the run config."""

    def __init__(self, filepath: str, config_path: str) -> None:
        self.directory = Path(filepath)
        self.config = RunConfigDataset(config_path)

    def load(self) -> DataFrame[PriceVersions]:
        manifest, tables = read_local(self.directory)
        if manifest["snapshot_id"] != self.config.load().snapshot_id:
            raise DatasetError("Evaluation requires its configured input snapshot")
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

    def __init__(self, filepath: str) -> None:
        super().__init__(copy_mode="assign")
        self.artifact = JSONDataset(filepath=filepath)

    def preview(self) -> JSONPreview:
        return self.artifact.preview()


class SnapshotPriceHandoff(MemoryDataset):
    """Pass verified prices to Kedro and preview rows from their snapshot Parquet."""

    def __init__(self, filepath: str) -> None:
        super().__init__(copy_mode="assign")
        self.filepath = Path(filepath)

    def preview(self, nrows: int = 100) -> TablePreview:
        return preview_rows(pl.read_parquet(self.filepath, n_rows=nrows))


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

    def parquet_stats(self) -> dict[str, int]:
        return _parquet_stats(Path(self._get_load_path()))

    def preview(self, nrows: int = 100) -> TablePreview:
        return preview_rows(self.load().head(nrows))



class SmardArchiveDataset(AbstractDataset[SmardArchive, SmardArchive]):
    """Open the registered archive using the collector's verification boundary."""

    def __init__(self, filepath: str, metadata: dict | None = None) -> None:
        self.metadata = metadata
        self.filepath = Path(filepath)

    def load(self) -> SmardArchive:
        return SmardArchive.read(self.filepath, BASELINE_INPUTS["prices"]["sha256"])

    def save(self, data: SmardArchive) -> None:
        raise DatasetError("The registered SMARD archive is read-only")

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.filepath)}

    def preview(self) -> TablePreview:
        with ZipFile(BytesIO(self.load().payload)) as archive:
            members = sorted(archive.infolist(), key=lambda entry: entry.filename)
            return TablePreview({"index": list(range(len(members))), "columns": ["ZIP member", "Bytes"],
                                 "data": [[entry.filename, entry.file_size] for entry in members]})


@dataclass
class PublishedFit(ModelFit):
    """A monthly fit reloaded from an immutable catalog version."""
    fit_id: str


class StandaloneFitSelection:
    """Resolve the selected immutable bundle for this delivery date and forecast configuration."""

    def __init__(self, filepath: str, delivery_date: str, config_path: str, fit_version: str | None) -> None:
        self.store = Path(filepath)
        if fit_version is not None and (not fit_version or fit_version in {".", ".."} or Path(fit_version).name != fit_version):
            raise ValueError("A published fit version must be one catalog version name")
        self.day = date.fromisoformat(delivery_date)
        self.config = RunConfigDataset(config_path)
        self.version = fit_version

    def bundle(self) -> Path:
        config = self.config.load()
        window = required_training_window(self.day, config.train_start)
        directories = ([self.store / self.version] if self.version is not None
                       else sorted(self.store.glob("*"), reverse=True))
        for directory in directories:
            path = directory / self.store.name
            manifest_path = path / "manifest.json"
            if not manifest_path.is_file():
                continue
            manifest = json.loads(manifest_path.read_bytes())
            saved = RunConfig.from_dict(manifest["config"])
            if _fit_window(manifest, saved) == window and replace(
                saved, evaluation_start=config.evaluation_start, end_exclusive=config.end_exclusive
            ) == config:
                return path
        raise FileNotFoundError(f"No matching published fit {self.version or '(latest)'} for {self.day}")


def _fit_window(manifest: dict, config: RunConfig) -> TrainingWindow:
    if "training_window" in manifest:
        return TrainingWindow.model_validate_json(json.dumps(manifest["training_window"]))
    return TrainingWindow(start=config.train_start, end_exclusive=date.fromisoformat(manifest["fit_day"]))


class StandaloneTrainingTable(PriceTable):
    """Preview the Parquet partition saved under the selected training session's native Kedro version."""

    def __init__(self, filepath: str, file_format: str, version: Version, selection: dict, metadata: dict) -> None:
        super().__init__(filepath=filepath, file_format=file_format, version=version, metadata=metadata)
        self.selection = StandaloneFitSelection(**selection)

    def resolve_load_version(self) -> str | None:
        # A concurrent trainer may already have saved a newer table.
        if self._version and not self._version.load and self._version.save:
            own = self._version.save
            if Path(self._get_versioned_path(own)).is_file():
                return own
        return super().resolve_load_version()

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
        if self.component == "training_window":
            value = _fit_window(manifest, RunConfig.from_dict(manifest["config"])).model_dump(mode="json")
        elif self.component == "seasonal_reference":
            value = json.loads((path / "reference.json").read_bytes())
        elif self.component == "fitted_models":
            value = {file.name: {"bytes": file.stat().st_size, "sha256": digest(file)} for file in sorted(path.glob("*.cbm"))}
        else:
            raise ValueError(f"Unknown saved fit component: {self.component}")
        return JSONPreview(json.dumps({"fit_id": path.parent.name, self.component: value}))


class StandaloneForecastTable(PriceTable):
    """Display an issued forecast only beside the same training evidence."""

    def __init__(self, filepath: str, file_format: str, selection: dict, metadata: dict) -> None:
        super().__init__(filepath=filepath, file_format=file_format, metadata=metadata)
        self.selection = StandaloneFitSelection(**selection)

    def _fit_ids(self) -> tuple[str, str]:
        issued = pl.read_parquet(Path(self._get_load_path()), columns=["fit_id"])["fit_id"].unique().item()
        return issued, self.selection.bundle().parent.name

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
            path = Path(self._get_load_path())
        else:
            raise DatasetError("Select the trained fit with --load-versions published_fit:<fit_id>")
        manifest = json.loads((path / "manifest.json").read_bytes())
        config = RunConfig.from_dict(manifest["config"])
        window = _fit_window(manifest, config)
        models = read_model_files(path, config.features.keys())
        reference = TypeAdapter(Reference).validate_json((path / "reference.json").read_bytes())
        return PublishedFit(models, reference, window, config, path.parent.name)

    def save(self, data: ModelFit) -> None:
        path = Path(self._get_save_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            staging = Path(tmp) / "bundle"
            save_models(staging, data.models)
            (staging / "reference.json").write_text(json.dumps(data.reference))
            (staging / "manifest.json").write_text(json.dumps(
                {"training_window": data.window.model_dump(mode="json"), "config": data.config.to_dict()}))
            staging.rename(path)
        self.published_path = path
        logging.getLogger(__name__).info("Published fit %s", path.parent.name)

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
        return JSONPreview(json.dumps({
            "fit_id": path.parent.name,
            "training_window": manifest.get("training_window") or {
                "start": manifest["config"]["train_start"], "end_exclusive": manifest["fit_day"]},
            "files_bytes": files,
            "config": manifest["config"],
            "reference": json.loads((path / "reference.json").read_bytes()),
            "failures": json.loads((path / "failures.json").read_bytes()),
        }))

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self._filepath), "version": str(self._version)}
