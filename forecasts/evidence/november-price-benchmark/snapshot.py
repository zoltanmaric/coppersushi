"""Rebuild the registered November snapshot from its immutable raw price archive."""
import argparse
import hashlib
from datetime import date, datetime, timedelta
import json
from pathlib import Path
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


def rebuild(raw: Path, recorded_manifest: Path, snapshot_id: str, destination: Path) -> None:
    """Verify the source archive and publish a complete, byte-identical snapshot."""
    if destination.exists():
        raise FileExistsError(destination)
    recorded = json.loads(recorded_manifest.read_bytes())
    if recorded["snapshot_id"] != snapshot_id:
        raise ValueError("Manifest differs from the registered snapshot ID")
    price_archive = raw / PAYLOADS["prices"]
    if digest(price_archive) != recorded["raw"]["prices"]["sha256"]:
        raise ValueError("Raw archive differs from the snapshot's price archive")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        output = Path(staging) / "snapshot"
        build_snapshot(raw, recorded_manifest, output)
        if (output / "manifest.json").read_bytes() != recorded_manifest.read_bytes():
            raise ValueError("Rebuilt manifest differs from the registered manifest")
        output.rename(destination)
    print(f"Verified rebuilt snapshot {snapshot_id}")


def build_snapshot(raw: Path, recorded_manifest: Path, output: Path) -> None:
    start, gap, end = date(2025, 10, 1), date(2026, 11, 21), date(2026, 12, 1)
    sources = {}
    responses = {}
    with ZipFile(raw / PAYLOADS["prices"]) as archive:
        for name in ("energycharts", "nordpool-ger-21"):
            response = archive.read(f"{name}.json")
            receipt = json.loads(archive.read(f"{name}-retrieval.json"))
            if hashlib.sha256(response).hexdigest() != receipt["sha256"]:
                raise ValueError(f"Source digest differs from the archived receipt for {name}")
            sources[name] = receipt
            responses[name] = json.loads(response)

    # The SMARD archive contains the whole window. Validate its prefix before merging.
    manifest = collect(raw, output, period=(start, gap))
    _, tables = read_local(output)
    original = InputReader(tables).realized_prices()
    missing = {t for t in quarters(start, end) if original.get(t) is None}
    if missing != set(quarters(gap, gap + timedelta(days=1))):
        raise ValueError("Expected the SMARD gap to cover only November 21")

    exchange = responses["nordpool-ger-21"]
    corroboration = responses["energycharts"]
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
    # These fields identify the original collection checkout, even on a later rebuild.
    recorded = json.loads(recorded_manifest.read_bytes())
    for field in ("code_revision", "exploratory_code"):
        manifest[field] = recorded[field]
    snapshot_id = identity(manifest)
    entry["key"] = f"snapshots/{snapshot_id}/prices.parquet"
    manifest["snapshot_id"] = snapshot_id
    (output / "manifest.json").write_bytes(canonical(manifest))
    read_local(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path, help="Directory containing the archived inputs/prices.zip")
    parser.add_argument("manifest", type=Path, help="Registered manifest downloaded from private storage")
    parser.add_argument("snapshot_id", help="Expected ID from the benchmark configuration")
    parser.add_argument("output", type=Path, help="New snapshot directory")
    args = parser.parse_args()
    rebuild(args.raw, args.manifest, args.snapshot_id, args.output)
