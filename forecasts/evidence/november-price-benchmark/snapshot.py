"""Freeze the November benchmark from the SMARD download and one approved auction day."""
import argparse
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from forecasts.inputs.fresh_sources import require_coverage
from forecasts.inputs.schemas import SCHEMAS
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import canonical, collect, identity, read_local
from forecasts.inputs.sources import PAYLOADS
from forecasts.market import quarters
from forecasts.provenance import digest


def build(raw: Path, evidence: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        output = Path(staging) / "snapshot"
        build_snapshot(raw, evidence, output)
        (Path(staging) / "benchmark-raw").rename(destination.parent / "benchmark-raw")
        output.rename(destination)


def build_snapshot(raw: Path, evidence: Path, output: Path) -> None:
    start, gap, end = date(2025, 10, 1), date(2026, 11, 21), date(2026, 12, 1)
    bundle = output.parent / "benchmark-raw"
    archive_path = bundle / PAYLOADS["prices"]
    archive_path.parent.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(raw / PAYLOADS["prices"], archive_path)
    sources = {}
    for name in ("energycharts", "nordpool-ger-21"):
        source = evidence / f"{name}.json"
        receipt = json.loads((evidence / f"{name}-retrieval.json").read_bytes())
        if digest(source) != receipt["sha256"] or receipt["status"] != 200:
            raise ValueError(f"Invalid response for {name}")
        sources[name] = {k: receipt[k] for k in ("url", "sha256", "retrieved_at_utc")}

        with ZipFile(archive_path, "a") as archive:
            archive.writestr(source.name, source.read_bytes())
            archive.writestr(f"{name}-retrieval.json", canonical(sources[name]))

    # The SMARD archive contains the whole window. Validate its prefix before merging.
    manifest = collect(bundle, output, period=(start, gap))
    _, tables = read_local(output)
    original = InputReader(tables).realized_prices()
    missing = {t for t in quarters(start, end) if original.get(t) is None}
    if missing != set(quarters(gap, gap + timedelta(days=1))):
        raise ValueError("Expected the SMARD gap to cover only November 21")

    exchange = json.loads((evidence / "nordpool-ger-21.json").read_bytes())
    corroboration = json.loads((evidence / "energycharts.json").read_bytes())
    if (exchange["areaStates"] != [{"state": "Final", "areas": ["GER"]}]
            or exchange["market"] != "DayAhead" or exchange["currency"] != "EUR"
            or corroboration["bidding_zone"] != "DE-LU" or corroboration["unit"] != "EUR / MWh"):
        raise ValueError("Wrong product for November 21")
    observed = {datetime.fromisoformat(r["timestamp"]): r["values"]["day_ahead_price"]
                for r in corroboration["data"]}
    receipt = sources["nordpool-ger-21"]
    rows = []
    for t, item in zip(sorted(missing), exchange["multiAreaEntries"], strict=True):
        value = item["entryPerArea"]["GER"]
        if datetime.fromisoformat(item["deliveryStart"]) != t or observed[t] != value:
            raise ValueError(f"Auction sources disagree at {t}")
        rows.append(dict(valid_utc=t, price_eur_mwh=value, raw_key=manifest["raw"]["prices"]["key"],
                         version_id=identity([receipt["sha256"], t.isoformat()]),
                         source_update_utc=datetime.fromisoformat(exchange["updatedAt"]),
                         retrieved_at_utc=datetime.fromisoformat(receipt["retrieved_at_utc"]),
                         timing_evidence="documented"))
    prices = pa.concat_tables([tables["prices"], pa.Table.from_pylist(rows, schema=SCHEMAS["prices"])])
    require_coverage(start, end, InputReader({"prices": prices}).realized_prices())
    path = output / "prices.parquet"
    pq.write_table(prices, path, compression="zstd", version="2.6")
    entry = manifest["files"]["prices"]
    entry.pop("key")
    entry.update(rows=len(prices), bytes=path.stat().st_size, sha256=digest(path))
    del manifest["snapshot_id"]
    manifest["required_period_berlin"]["end_exclusive"] = end.isoformat()
    manifest["price_exception"] = dict(delivery_date=gap.isoformat(), quarters=len(rows), sources=sources)
    manifest["timing_limits"]["prices"] += " November 21 uses the exchange update with later corroboration."
    snapshot_id = identity(manifest)
    entry["key"] = f"snapshots/{snapshot_id}/prices.parquet"
    manifest["snapshot_id"] = snapshot_id
    (output / "manifest.json").write_bytes(canonical(manifest))
    read_local(output)
    print(snapshot_id)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("raw", "evidence", "output"):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    build(args.raw, args.evidence, args.output)
