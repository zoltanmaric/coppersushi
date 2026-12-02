"""Declared sources and pinned replay share the persisted snapshot identity."""
from datetime import date
from email.message import Message
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request
from zipfile import ZipFile

import pytest
from kedro.io import DatasetError

from forecasts.config import RunConfig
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

    previews = [catalog["declare_snapshot.collected_snapshot"], catalog["declared_prices"]]
    config_path.write_text(json.dumps({**bound.to_dict(), "snapshot_id": "0" * 64}))
    for dataset in previews:
        with pytest.raises(DatasetError, match="configured input snapshot"):
            dataset.preview()
    config_path.write_text(json.dumps(bound.to_dict()))
    (snapshot_path / "prices.parquet").write_bytes(b"corrupt")
    for dataset in previews:
        with pytest.raises((DatasetError, ValueError), match="checksum mismatch"):
            dataset.preview()



def test_failed_collection_leaves_no_published_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "source.json"
    path.write_text('{"source":"registered_archives","archive_root":"missing"}')
    source = SnapshotDeclarationDataset(str(path)).load()
    destination = tmp_path / "snapshot"
    with pytest.raises(FileNotFoundError):
        collect_declared_snapshot(source, destination)
    assert not destination.exists()


def test_stock_failed_backtest_can_retry_with_bound_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    from kedro.framework.session import KedroSession
    from kedro.framework.startup import bootstrap_project

    start, end = date(2026, 9, 29), date(2026, 9, 30)
    archive = tmp_path / "source" / PAYLOADS["prices"]
    archive.parent.mkdir(parents=True)
    with ZipFile(archive, "w") as data:
        data.writestr("prices/week.json", json.dumps({"series": [[int(q.timestamp() * 1000), 42.0]
                                                                 for q in quarters(start, end)]}))
        data.writestr("retrieval.json", '{"retrieved_at_utc":"2026-10-01T10:00:00+02:00"}')
    declaration = tmp_path / "declaration.json"
    declaration.write_text(json.dumps({"source": "receipted_prices", "archive_root": "source",
                                       "start": start.isoformat(), "end_exclusive": end.isoformat()}))
    settings = json.loads((PROJECT.parent / "run-config.json").read_bytes())
    del settings["snapshot_id"]
    cfg = tmp_path / "settings.json"
    cfg.write_text(json.dumps(settings))
    snapshot, output = tmp_path / "collected", tmp_path / "failed"
    monkeypatch.setenv("KEDRO_DISABLE_TELEMETRY", "1")
    project = tmp_path / "kedro"
    shutil.copytree(PROJECT / "conf", project / "conf")
    shutil.copyfile(PROJECT / "pyproject.toml", project / "pyproject.toml")
    (project / "price_flow").symlink_to(PROJECT / "price_flow", target_is_directory=True)
    bootstrap_project(project)
    monkeypatch.chdir(project)
    params = {"snapshot_path": str(snapshot), "snapshot_declaration": str(declaration),
              "config_path": str(cfg), "backtest_output": str(output)}
    with KedroSession.create(project_path=project, runtime_params=params) as session:
        with pytest.raises(ValueError, match="missing quarters") as first:
            session.run(pipeline_names=["backtest_from_sources"])
    bound = json.loads((output / "config.json").read_bytes())
    identity = json.loads((snapshot / "manifest.json").read_bytes())["snapshot_id"]
    assert bound == RunConfig.from_dict({**settings, "snapshot_id": identity}).to_dict()
    assert not (output / "models").exists()
    retry = {"snapshot_path": str(snapshot), "config_path": str(output / "config.json"),
             "backtest_output": str(tmp_path / "retry")}
    with KedroSession.create(project_path=project, runtime_params=retry) as session:
        with pytest.raises(type(first.value)) as repeated:
            session.run()
    assert str(repeated.value) == str(first.value)


def test_downloaded_source_keeps_archive_and_aware_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forecasts.inputs import fresh_sources

    start, end = date(2026, 9, 28), date(2026, 9, 29)
    delivery = list(quarters(start, end))
    timestamp = int(delivery[0].timestamp() * 1000)

    def fetch(request: Request) -> tuple[bytes, dict[str, str]]:
        body = ({"timestamps": [timestamp]} if request.full_url.endswith("index_quarterhour.json")
                else {"series": [[int(q.timestamp() * 1000), 42.0] for q in delivery]})
        return json.dumps(body).encode(), {"url": request.full_url, "retrieved_at_utc": "2026-10-01T10:00:00+00:00"}

    monkeypatch.setattr(fresh_sources, "_fetch", fetch)
    path = tmp_path / "source.json"
    path.write_text(json.dumps({"source": "download_prices", "start": start.isoformat(), "end_exclusive": end.isoformat()}))
    destination = tmp_path / "snapshot"
    snapshot = collect_declared_snapshot(SnapshotDeclarationDataset(str(path)).load(), destination)
    assert verify_collected_prices(snapshot).height == len(delivery)
    assert (destination / "raw" / PAYLOADS["prices"]).is_file()
    evidence = json.loads((destination / "prices-retrieval.json").read_bytes())
    assert evidence["retrieved_at_utc"] == "2026-10-01T10:00:00+00:00"
    assert len(evidence["files"]) == 2
    assert evidence["timing_evidence"] == "assumed"

def test_failed_weekly_download_reports_affected_week(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forecasts.inputs import fresh_sources
    from forecasts.kedro.price_flow.snapshot_pipeline import DownloadPrices

    start, end = date(2026, 9, 7), date(2026, 9, 19)
    first, second = [int(next(quarters(day, end)).timestamp() * 1000)
                     for day in (start, date(2026, 9, 14))]
    failed_url = fresh_sources.SMARD + f"4169_DE_quarterhour_{second}.json"
    failure = HTTPError(failed_url, 503, "Service Unavailable", Message(), None)

    def fetch(request: Request) -> tuple[bytes, dict[str, str]]:
        if request.full_url == failed_url:
            raise failure
        body = {"timestamps": [first, second]} if request.full_url.endswith("index_quarterhour.json") else {"series": []}
        return json.dumps(body).encode(), {"retrieved_at_utc": "2026-09-20T10:00:00Z"}

    monkeypatch.setattr(fresh_sources, "_fetch", fetch)
    destination = tmp_path / "snapshot"
    declaration = DownloadPrices(source="download_prices", start=start, end_exclusive=end)
    with pytest.raises(OSError, match="Berlin week starting 2026-09-14") as error:
        collect_declared_snapshot(declaration, destination)
    assert failed_url in str(error.value)
    assert "503" in str(error.value)
    assert error.value.__cause__ is failure
    assert not destination.exists()
