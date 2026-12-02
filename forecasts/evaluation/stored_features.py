"""Verify retained feature rows before they can feed a saved-model evaluation."""
import hashlib
import json
from pathlib import Path

from kedro.io import DatasetError
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.backtest.fit_dataset import FitBundleDataset
from forecasts.config import RunConfig
from forecasts.datasets import PriceTable, VerifiedPriceSnapshot
from forecasts.model.features import build_day_ahead_price_features, build_feature_requests
from forecasts.model.tables import Features
from forecasts.provenance import digest


class StoredFeatureTable(PriceTable):
    """Read the exact feature artifact bound to the source run's verified models."""

    def __init__(self, *, filepath: str, snapshot_path: str, file_format: str) -> None:
        super().__init__(filepath=filepath, file_format=file_format)
        self.file = Path(filepath)
        self.snapshot = VerifiedPriceSnapshot(snapshot_path, str(self.file.parent / "config.json"))

    def load(self) -> DataFrame[Features]:
        records, config = FitBundleDataset(self.file.parent).read_manifest()
        prices = self.snapshot.load()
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
            requests = build_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
            rebuilt = build_day_ahead_price_features(prices, requests)
            _verify_rebuilt(rows, rebuilt, self.file, config)
        return rows

    def save(self, data: pl.DataFrame) -> None:
        raise DatasetError("Saved source features are read-only")


def _verify_rebuilt(rows: DataFrame[Features], expected: DataFrame[Features], path: Path, config: RunConfig) -> None:
    if rows.schema != expected.schema or rows.height != expected.height:
        raise ValueError(f"{path}: saved feature schema or row count differs from snapshot {config.snapshot_id}")
    for name in expected.columns:
        actual, rebuilt = rows[name], expected[name]
        if actual.equals(rebuilt):
            continue
        same = actual.eq_missing(rebuilt)
        if name in ("price_day_1_mean", "price_day_7_mean"):
            # Parallel reductions can differ in the last bits of daily means.
            same = same | actual.is_close(rebuilt, rel_tol=1e-12, abs_tol=1e-12).fill_null(False)
        failures = (~same).arg_true()
        if len(failures):
            instant = expected["delivery_utc"][failures.item(0)]
            raise ValueError(f"{path}: {name} differs from snapshot {config.snapshot_id} at {instant}")
