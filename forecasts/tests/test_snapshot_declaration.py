"""Declared sources and pinned replay share the persisted snapshot identity."""
from datetime import date
from email.message import Message
from hashlib import sha256
from http.client import IncompleteRead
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
from forecasts.backtest.from_sources import BoundRunConfigDataset, bind_snapshot_to_run_config
from forecasts.datasets import SnapshotJSONHandoff, SnapshotPriceHandoff
from forecasts.inputs.declared_snapshot import (
    SnapshotDeclarationDataset, publish_price_snapshot, load_verified_snapshot_prices,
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
    snapshot = publish_price_snapshot(source, snapshot_path)
    rows = load_verified_snapshot_prices(snapshot)
    assert rows.height == 100
    with pytest.raises(FileExistsError, match="already exists"):
        publish_price_snapshot(source, snapshot_path)

    settings = json.loads((PROJECT / "run-config.json").read_bytes())
    del settings["snapshot_id"]
    bound = bind_snapshot_to_run_config(settings, snapshot)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(bound.to_dict()))
    params = {"snapshot_path": str(snapshot_path), "config_path": str(config_path),
              "snapshot_declaration": str(declaration_path), "backtest_output": str(tmp_path)}
    loader = ReplayConfigLoader(str(PROJECT / "conf"), runtime_params=params, **CONFIG_LOADER_ARGS)
    assert loader["parameters"]["snapshot_path"] == snapshot_path
    catalog = forecast_catalog(params)
    assert catalog.load("verified_price_snapshot").equals(rows)
    declaration = catalog["snapshot_declaration"]
    collected = catalog["prepare_backtest_snapshot.collected_snapshot"]
    run_config = catalog["snapshot_run_config"]
    prices = catalog["verified_snapshot_prices"]
    assert isinstance(declaration, SnapshotDeclarationDataset)
    assert isinstance(collected, SnapshotJSONHandoff)
    assert isinstance(run_config, BoundRunConfigDataset)
    assert isinstance(prices, SnapshotPriceHandoff)
    assert json.loads(declaration.preview())["archive_root"] == "source"
    assert json.loads(collected.preview())["snapshot_id"] == snapshot.snapshot_id
    assert json.loads(run_config.preview()) == bound.to_dict()
    preview = prices.preview(nrows=2)
    assert len(preview["data"]) == 2
    assert preview["data"][0] == list(rows.row(0))
    assert preview["columns"] == [f"{name} · {dtype}" for name, dtype in rows.schema.items()]

    previews = (collected, prices)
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
        publish_price_snapshot(source, destination)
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
    settings = json.loads((PROJECT / "run-config.json").read_bytes())
    del settings["snapshot_id"]
    cfg = tmp_path / "settings.json"
    cfg.write_text(json.dumps(settings))
    snapshot, output = tmp_path / "collected", tmp_path / "failed"
    monkeypatch.setenv("KEDRO_DISABLE_TELEMETRY", "1")
    project = tmp_path / "forecasts"
    shutil.copytree(PROJECT / "conf", project / "conf")
    shutil.copyfile(PROJECT / "pyproject.toml", project / "pyproject.toml")
    bootstrap_project(project)
    monkeypatch.chdir(project)
    params = {"snapshot_path": str(snapshot), "snapshot_declaration": str(declaration),
              "config_path": str(cfg), "backtest_output": str(output)}
    with KedroSession.create(project_path=project, runtime_params=params) as session:
        with pytest.raises(ValueError, match="missing quarters") as first:
            assert isinstance(session, KedroSession)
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
    snapshot = publish_price_snapshot(SnapshotDeclarationDataset(str(path)).load(), destination)
    assert load_verified_snapshot_prices(snapshot).height == len(delivery)
    assert (destination / "raw" / PAYLOADS["prices"]).is_file()
    evidence = json.loads((destination / "prices-retrieval.json").read_bytes())
    assert evidence["retrieved_at_utc"] == "2026-10-01T10:00:00+00:00"
    assert len(evidence["files"]) == 2
    assert evidence["timing_evidence"] == "assumed"

@pytest.mark.parametrize("response,error_type,detail", [
    (HTTPError("", 503, "Service Unavailable", Message(), None), OSError, "503"),
    (IncompleteRead(b"partial", 40), OSError, "bytes read"),
    (b'{"series":', ValueError, "Expecting value"),
])
def test_failed_weekly_download_reports_affected_week(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      response: Exception | bytes, error_type: type[Exception],
                                                      detail: str) -> None:
    from forecasts.inputs import fresh_sources
    from forecasts.inputs.declared_snapshot import DownloadPrices

    start, end = date(2026, 9, 7), date(2026, 9, 19)
    first, second = [int(next(quarters(day, end)).timestamp() * 1000)
                     for day in (start, date(2026, 9, 14))]
    failed_url = fresh_sources.SMARD + f"4169_DE_quarterhour_{second}.json"

    def fetch(request: Request) -> tuple[bytes, dict[str, str]]:
        if request.full_url == failed_url:
            if isinstance(response, Exception):
                raise response
            data = response
        else:
            body = {"timestamps": [first, second]} if request.full_url.endswith("index_quarterhour.json") else {"series": []}
            data = json.dumps(body).encode()
        return data, {"retrieved_at_utc": "2026-09-20T10:00:00Z"}

    monkeypatch.setattr(fresh_sources, "_fetch", fetch)
    destination = tmp_path / "snapshot"
    declaration = DownloadPrices(source="download_prices", start=start, end_exclusive=end)
    with pytest.raises(error_type, match="Berlin week starting 2026-09-14") as error:
        publish_price_snapshot(declaration, destination)
    assert failed_url in str(error.value)
    assert detail in str(error.value)
    if isinstance(response, Exception):
        assert error.value.__cause__ is response
    else:
        assert isinstance(error.value.__cause__, json.JSONDecodeError)
    assert not destination.exists()


def test_receipted_collection_uses_one_archive_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forecasts.inputs.declared_snapshot import ReceiptedPrices

    start, end = date(2026, 9, 28), date(2026, 9, 29)
    path = tmp_path / PAYLOADS["prices"]
    path.parent.mkdir(parents=True)
    replacement = tmp_path / "replacement.zip"
    for target, price, hour in ((path, 12, 9), (replacement, 37, 10)):
        with ZipFile(target, "w") as archive:
            archive.writestr("prices/week.json", json.dumps({"series": [
                [int(q.timestamp() * 1000), price] for q in quarters(start, end)]}))
            archive.writestr("retrieval.json", json.dumps({"retrieved_at_utc": f"2026-09-30T{hour:02d}:00:00Z"}))
    original = path.read_bytes()
    read_member = ZipFile.read

    def replace_after_receipt(archive: ZipFile, name: str, pwd: bytes | None = None) -> bytes:
        data = read_member(archive, name, pwd)
        if name == "retrieval.json" and replacement.exists():
            replacement.replace(path)
        return data

    monkeypatch.setattr(ZipFile, "read", replace_after_receipt)
    declaration = ReceiptedPrices(source="receipted_prices", archive_root=tmp_path, start=start, end_exclusive=end)
    snapshot = publish_price_snapshot(declaration, tmp_path / "snapshot")
    prices = load_verified_snapshot_prices(snapshot)
    manifest = json.loads((snapshot.directory / "manifest.json").read_bytes())
    receipt = json.loads((snapshot.directory / "prices-retrieval.json").read_bytes())
    assert path.read_bytes() != original
    assert manifest["raw"]["prices"]["sha256"] == sha256(original).hexdigest()
    assert receipt["retrieved_at_utc"] == "2026-09-30T09:00:00Z"
    assert prices["price_eur_mwh"].unique().to_list() == [12]


def test_registered_archive_replacement_preserves_decoded_and_retained_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forecasts.inputs import snapshot, sources
    from forecasts.inputs.declared_snapshot import RegisteredArchives

    fixtures = PROJECT / "source_audit/tests/fixtures"
    root = tmp_path / "source"
    (root / "inputs").mkdir(parents=True)
    with ZipFile(root / PAYLOADS["prices"], "w") as archive:
        archive.writestr("prices/week.json", '{"series":[[1774742400000,42]]}')
    with ZipFile(root / PAYLOADS["weather"], "w") as archive:
        archive.write(fixtures / "history.json", "history.json")
    with ZipFile(root / PAYLOADS["demand"], "w") as archive:
        archive.write(PROJECT / "inputs/tests/fixtures/demand.csv", "DayAheadTotalLoadForecast_6.1.B_r3.csv")
    for name, relative in PAYLOADS.items():
        payload = (root / relative).read_bytes()
        monkeypatch.setitem(sources.BASELINE_INPUTS, name, {
            "path": relative, "bytes": len(payload), "sha256": sha256(payload).hexdigest(),
        })
    monkeypatch.setattr(snapshot, "WEATHER_LOCATIONS", [("Hamburg", 53.55, 9.99)])

    def replace_after_verification(data_root: Path) -> dict[str, sources.SourceArchive]:
        archives = sources.read_registered_archives(data_root)
        for name in ("weather", "demand"):
            replacement = tmp_path / "replacement.zip"
            replacement.write_bytes(b"replaced")
            replacement.replace(data_root / PAYLOADS[name])
        return archives

    monkeypatch.setattr(snapshot, "read_registered_archives", replace_after_verification)
    published = publish_price_snapshot(RegisteredArchives(source="registered_archives", archive_root=root), tmp_path / "snapshot")
    manifest, tables = snapshot.read_local(published.directory)
    assert 8.0 in tables["weather"]["value"].to_pylist()
    assert 1100.0 in tables["demand"]["demand_mw"].to_pylist()
    for name in ("weather", "demand"):
        receipt = (published.directory / f"{name}-retrieval.json").read_bytes()
        entry = manifest["raw"][name]
        assert sha256(receipt).hexdigest() == entry["metadata_sha256"]
        assert json.loads(receipt)["source_archive_sha256"] == entry["sha256"] == sources.BASELINE_INPUTS[name]["sha256"]
    receipt = json.loads((published.directory / "weather-retrieval.json").read_bytes())
    assert receipt["retrieved_at_utc"] == json.loads((fixtures / "history.json").read_bytes())["retrieved_at_utc"]
