"""Verify retained feature rows before they can feed a saved-model evaluation."""
import hashlib
import json

from kedro.io import DatasetError
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.backtest.fit_dataset import FitBundleDataset
from forecasts.config import RunConfig
from forecasts.datasets import BacktestFeatureTable
from forecasts.inputs.prices import price_revisions_sha256
from forecasts.model.feature_evidence import verify_saved_features
from forecasts.model.tables import Features
from forecasts.provenance import digest


class StoredFeatureTable(BacktestFeatureTable):
    """Read the exact feature artifact bound to the source run's verified models."""

    def load(self) -> DataFrame[Features]:
        prices = self.prices()
        records, config = FitBundleDataset(self.file.parent).read_manifest()
        price_hashes = {record.price_revisions_sha256 for record in records}
        if price_hashes != {None}:
            if price_hashes != {price_revisions_sha256(prices)}:
                raise ValueError(f"{self.file.parent}: supplied price revisions differ from the producing run")
        elif self.reader_prices is not None and not prices.equals(self.snapshot.load()):
            raise ValueError(f"{self.file.parent}: supplied price revisions differ from the verified source snapshot")
        payload = self.file.read_bytes()
        hashes = {record.features_sha256 for record in records}
        if len(hashes) != 1:
            raise ValueError(f"{self.file}: model records disagree about the saved feature checksum")
        manifest_file = self.file.parent / "manifest.json"
        if manifest_file.exists():
            manifest = json.loads(manifest_file.read_bytes())
            if RunConfig.from_dict(manifest["config"]) != config:
                raise ValueError(f"{self.file}: tracked run configuration differs from the saved model configuration")
            artifacts = manifest.get("artifacts", {})
            evidence = "fit_diagnostics.json" if (self.file.parent / "fit_diagnostics.json").exists() else "report.json"
            for name in ("config.json", evidence):
                if artifacts.get(name) != digest(self.file.parent / name):
                    raise ValueError(f"{self.file}: tracked run checksum differs for {name}")
            tracked_hash = artifacts.get("features.parquet")
            if not tracked_hash:
                raise ValueError(f"{self.file}: tracked run has no saved feature checksum")
            hashes.add(tracked_hash)
        expected = hashes - {None}
        if expected and expected != {hashlib.sha256(payload).hexdigest()}:
            raise ValueError(f"{self.file}: checksum differs from the run bound to snapshot {config.snapshot_id}")
        rows = Features.validate(pl.read_parquet(payload))
        if not expected:
            verify_saved_features(rows, prices, config, self.file)
        return rows

    def save(self, data: pl.DataFrame) -> None:
        raise DatasetError("Saved source features are read-only")
