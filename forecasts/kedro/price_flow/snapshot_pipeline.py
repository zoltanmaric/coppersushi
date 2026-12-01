"""Declare a new local snapshot and bind its verified identity to a backtest."""
from dataclasses import dataclass
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal, Self

from kedro.io import AbstractDataset, DatasetError
from kedro.pipeline import Node, Pipeline
from kedro_datasets._typing import JSONPreview
from kedro_datasets.json import JSONDataset
from pandera.typing.polars import DataFrame
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from forecasts.config import RunConfig, SnapshotId
from forecasts.inputs.fresh_sources import fetch_sources
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions, read_prices
from forecasts.inputs.snapshot import canonical, collect, read_local
from forecasts.kedro.price_flow.datasets import RunConfigDataset
from forecasts.model.operations import table_node


class RegisteredArchives(BaseModel):
    """The registered prices, demand and weather archives beneath a local root."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: Literal["registered_archives"]
    archive_root: Path


class PricePeriod(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    start: date
    end_exclusive: date

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start >= self.end_exclusive:
            raise ValueError("The collection period must include at least one delivery day")
        return self


class ReceiptedPrices(PricePeriod):
    """Reuse a previously downloaded SMARD archive with its retrieval receipt."""
    source: Literal["receipted_prices"]
    archive_root: Path


class DownloadPrices(PricePeriod):
    """Retrieve the declared Berlin delivery period from SMARD."""
    source: Literal["download_prices"]


type SnapshotDeclaration = Annotated[RegisteredArchives | ReceiptedPrices | DownloadPrices, Field(discriminator="source")]


class SnapshotDeclarationDataset(AbstractDataset[SnapshotDeclaration, SnapshotDeclaration]):
    """Read an explicit source declaration with paths relative to its JSON file."""

    def __init__(self, filepath: str) -> None:
        self.filepath = Path(filepath).resolve()

    def load(self) -> SnapshotDeclaration:
        declaration = TypeAdapter(SnapshotDeclaration).validate_json(self.filepath.read_bytes())
        if isinstance(declaration, (RegisteredArchives, ReceiptedPrices)):
            root = (self.filepath.parent / declaration.archive_root).resolve()
            return declaration.model_copy(update={"archive_root": root})
        return declaration

    def save(self, data: SnapshotDeclaration) -> None:
        raise DatasetError("Snapshot declarations are read-only")

    def preview(self) -> JSONPreview:
        return JSONDataset(filepath=str(self.filepath)).preview()

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.filepath)}


class BoundRunConfigDataset(RunConfigDataset):
    """Publish the settings bound to the collected snapshot before fitting begins."""

    def save(self, data: RunConfig) -> None:
        self.filepath.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.filepath.parent) as tmp:
            staged = Path(tmp) / "config.json"
            staged.write_bytes(canonical(data.to_dict()))
            try:
                os.link(staged, self.filepath)
            except FileExistsError:
                if self.load() != data:
                    raise DatasetError(f"Different bound settings already exist at {self.filepath}")

    def _exists(self) -> bool:
        return self.filepath.is_file()


@dataclass(frozen=True)
class CollectedSnapshot:
    """A newly published local snapshot and its content identity."""
    directory: Path
    snapshot_id: SnapshotId


def collect_declared_snapshot(declaration: SnapshotDeclaration, destination: Path | None) -> CollectedSnapshot:
    """Publish a complete manifest and tables together in a fresh directory."""
    if destination is None:
        raise ValueError("Pass --params=snapshot_path=<new directory> for the declared snapshot")
    if destination.exists():
        raise FileExistsError(f"Snapshot destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / "snapshot"
        if isinstance(declaration, RegisteredArchives):
            manifest = collect(declaration.archive_root, staged)
        else:
            period = declaration.start, declaration.end_exclusive
            if isinstance(declaration, DownloadPrices):
                archive_root = Path(tmp) / "raw"
                fetch_sources(archive_root, *period)
            else:
                archive_root = declaration.archive_root
            manifest = collect(archive_root, staged, period=period)
            if isinstance(declaration, DownloadPrices):
                archive_root.rename(staged / "raw")
        snapshot_id = SnapshotId(manifest["snapshot_id"])
        staged.rename(destination)
    return CollectedSnapshot(destination, snapshot_id)


def bind_snapshot(run_settings: Report, snapshot: CollectedSnapshot) -> RunConfig:
    """Validate the experiment settings with the identity emitted by collection."""
    return RunConfig.from_dict({**run_settings, "snapshot_id": str(snapshot.snapshot_id)})


def verify_collected_prices(snapshot: CollectedSnapshot) -> DataFrame[PriceVersions]:
    """Reload and verify the persisted snapshot before its prices enter the backtest."""
    manifest, tables = read_local(snapshot.directory)
    if manifest["snapshot_id"] != snapshot.snapshot_id:
        raise ValueError("Collected snapshot identity changed before evaluation")
    return read_prices(tables["prices"])


def declared_snapshot_pipeline(backtest: Pipeline) -> Pipeline:
    """Feed the newly collected snapshot and bound settings to the standard backtest."""
    collect_inputs = Pipeline([
        Node(collect_declared_snapshot, ["snapshot_declaration", "params:snapshot_destination"], "collected_snapshot"),
        Node(bind_snapshot, ["backtest_settings", "collected_snapshot"], "declared_run_config"),
        table_node(verify_collected_prices, "collected_snapshot", "declared_prices"),
    ], namespace="declare_snapshot", inputs={"snapshot_declaration", "backtest_settings"},
       parameters="snapshot_destination", outputs={"declared_prices", "declared_run_config"})
    return collect_inputs + Pipeline(backtest, inputs={
        "verified_price_snapshot": "declared_prices", "forecast_run_config": "declared_run_config"})
