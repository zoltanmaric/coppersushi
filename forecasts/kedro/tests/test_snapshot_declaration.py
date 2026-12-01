"""Declared sources and pinned replay share the persisted snapshot identity."""
from datetime import date
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from forecasts.catalog import CONFIG_LOADER_ARGS, PROJECT, ReplayConfigLoader, forecast_catalog
from forecasts.inputs.sources import PAYLOADS
from forecasts.kedro.price_flow.snapshot_pipeline import (
    SnapshotDeclarationDataset, bind_snapshot, collect_declared_snapshot, verify_collected_prices,
)
from forecasts.market import quarters


def test_receipted_collection_and_replay_bind_same_source(tmp_path: Path) -> None:
    start, end = date(2026, 10, 25), date(2026, 10, 26)
    series = [[int(q.timestamp() * 1000), 42.0] for q in quarters(start, end)]
    archive = tmp_path / "source" / PAYLOADS["prices"]
    archive.parent.mkdir(parents=True)
    with ZipFile(archive, "w") as data:
        data.writestr("prices/week.json", json.dumps({"series": series}))
        data.writestr("retrieval.json", '{"retrieved_at_utc":"2026-10-26T09:00:00Z"}')
    declaration_path = tmp_path / "source.json"
    declaration_path.write_text(json.dumps({"source": "receipted_prices", "archive_root": "source",
                                           "start": start.isoformat(), "end_exclusive": end.isoformat()}))
    source = SnapshotDeclarationDataset(str(declaration_path)).load()
    snapshot_path = tmp_path / "snapshot"
    snapshot = collect_declared_snapshot(source, snapshot_path)
    rows = verify_collected_prices(snapshot)
    assert rows.height == 100
    with pytest.raises(FileExistsError, match="already exists"):
        collect_declared_snapshot(source, snapshot_path)

    settings = json.loads((PROJECT.parent / "run-config.json").read_bytes())
    del settings["snapshot_id"]
    bound = bind_snapshot(settings, snapshot)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(bound.to_dict()))
    params = {"snapshot_path": str(snapshot_path), "config_path": str(config_path),
              "snapshot_declaration": str(declaration_path), "backtest_output": str(tmp_path)}
    loader = ReplayConfigLoader(str(PROJECT / "conf"), runtime_params=params, **CONFIG_LOADER_ARGS)
    assert loader["parameters"]["snapshot_path"] == snapshot_path
    catalog = forecast_catalog(params)
    assert catalog.load("verified_price_snapshot").equals(rows)
    assert json.loads(catalog["snapshot_declaration"].preview())["archive_root"] == "source"
    assert json.loads(catalog["declare_snapshot.collected_snapshot"].preview())["snapshot_id"] == snapshot.snapshot_id
    assert json.loads(catalog["declared_run_config"].preview()) == bound.to_dict()
    preview = catalog["declared_prices"].preview(nrows=2)
    assert len(preview["data"]) == 2
    assert preview["data"][0] == list(rows.row(0))
    assert preview["columns"] == [f"{name} · {dtype}" for name, dtype in rows.schema.items()]


def test_failed_collection_leaves_no_published_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "source.json"
    path.write_text('{"source":"registered_archives","archive_root":"missing"}')
    source = SnapshotDeclarationDataset(str(path)).load()
    destination = tmp_path / "snapshot"
    with pytest.raises(FileNotFoundError):
        collect_declared_snapshot(source, destination)
    assert not destination.exists()
