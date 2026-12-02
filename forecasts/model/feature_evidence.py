"""Check retained point-in-time price features against the physical source revisions."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq

from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.inputs.prices import PriceVersions, price_revisions_sha256
from forecasts.inputs.snapshot import identity
from forecasts.model.features import build_day_ahead_price_features, build_feature_requests
from forecasts.model.tables import Features


def feature_metadata(rows: pl.DataFrame, revisions_sha256: str, config: RunConfig) -> dict[str, str]:
    """Bind the written row values to their price source and evaluation settings."""
    values = rows.write_csv(datetime_format="%Y-%m-%dT%H:%M:%S%.6fZ", quote_style="always")
    return {"forecast.features_sha256": sha256(values.encode()).hexdigest(),
            "forecast.price_revisions_sha256": revisions_sha256,
            "forecast.config_sha256": identity(config.to_dict())}


def read_feature_artifact(payload: bytes, prices: DataFrame[PriceVersions], config: RunConfig, path: Path) -> DataFrame[Features]:
    rows = Features.validate(pl.read_parquet(payload))
    footer = pq.read_metadata(BytesIO(payload)).metadata or {}
    if not any(key.startswith(b"forecast.") for key in footer):
        verify_saved_features(rows, prices, config, path)
        return rows
    for name, value in feature_metadata(rows, price_revisions_sha256(prices), config).items():
        if footer.get(name.encode()) != value.encode():
            raise ValueError(f"{path}: retained feature file differs from {name} for snapshot {config.snapshot_id}")
    return rows


def verify_saved_features(rows: DataFrame[Features], prices: DataFrame[PriceVersions], config: RunConfig, path: Path) -> None:
    requests = build_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
    expected = build_day_ahead_price_features(prices, requests)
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
