"""Rebuild the fixed November 30 price snapshot from its retained source bundle."""
import argparse
from collections.abc import Iterator
import csv
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
import gzip
import json
from pathlib import Path
from typing import Literal
from zipfile import ZipFile

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from coppersushi.pipelines.market_data.resolution import PublishedPrice
from forecasts.inputs.schemas import SCHEMAS, VERSION, describe
from forecasts.inputs.snapshot import canonical, identity, read_local
from forecasts.market import BERLIN, require_quarters
from forecasts.provenance import digest

START = date(2025, 10, 1)
END = date(2026, 12, 1)
SPREAD_DAY = date(2026, 11, 21)
SNAPSHOT_ID = "21bfb70f5c856f6257b3879bda566a7934183dd678f0b76b908cea045b92faee"
BUNDLE_NAME = "canonical-source-files.zip"
BUNDLE_SHA256 = "43a59d4417e878290f79e3979e34eecf6f770fe305685ebf79864cc5a1b28da5"


@dataclass(frozen=True)
class PriceVersion:
    """A price version and the cutoff and source evidence used in replay."""

    interval: datetime
    available_at: datetime
    price: Decimal
    source_file: str
    timing: Literal["documented", "assumed"]

    def record(self) -> dict[str, object]:
        """Serialize the version using the frozen snapshot schema."""
        return {
            "valid_utc": self.interval,
            "source_update_utc": self.available_at,
            "retrieved_at_utc": None,
            "price_eur_mwh": float(self.price),
            "timing_evidence": self.timing,
            "raw_key": self.source_file,
            "version_id": identity([
                self.source_file, self.interval.isoformat(),
                self.available_at.isoformat(), self.timing, str(self.price),
            ]),
        }


class SmardMetadata(BaseModel):
    """Timestamp of the retained SMARD edition."""

    created: int


class SmardWeek(BaseModel):
    """SMARD quarter-hour prices and their file creation time."""

    meta_data: SmardMetadata
    series: list[tuple[int, Decimal | None]]


class JaoSpread(BaseModel):
    """Austria-to-Germany price spread for one quarter."""

    interval: AwareDatetime = Field(alias="dateTimeUtc")
    price: Decimal = Field(alias="border_AT_DE")


class JaoDay(BaseModel):
    """JAO's published spread rows."""

    data: list[JaoSpread]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("snapshot", type=Path, help="New output directory")
    args = parser.parse_args()
    rebuild(args.bundle, args.snapshot)
    print(SNAPSHOT_ID)


def rebuild(bundle: Path, output: Path) -> None:
    """Verify the source bundle and write the exact price snapshot into a new directory."""
    if digest(bundle) != BUNDLE_SHA256:
        raise ValueError("Canonical source bundle checksum mismatch")
    with ZipFile(bundle) as archive:
        records = _records(archive)
    table = pa.Table.from_pylist([records[key] for key in sorted(records)], schema=SCHEMAS["prices"])

    output.mkdir(parents=True)
    path = output / "prices.parquet"
    pq.write_table(table, path, compression="zstd")
    entry = {
        "file": path.name,
        "rows": table.num_rows,
        "bytes": path.stat().st_size,
        "sha256": digest(path),
        "schema": describe("prices"),
        "valid_min": pc.min(table["valid_utc"]).as_py().isoformat(),
        "valid_max": pc.max(table["valid_utc"]).as_py().isoformat(),
    }
    manifest = {
        "schema_version": VERSION,
        "files": {"prices": entry},
        "raw": {"prices": {
            "file": BUNDLE_NAME,
            "sha256": BUNDLE_SHA256,
            "bytes": bundle.stat().st_size,
        }},
        "timing_limits": {"prices": (
            "ENTSO-E update or dated SMARD edition or archive receipt. "
            "Otherwise assume SMARD by end of previous delivery day, or JAO at 15:50 D-1 "
            "with dated ENTSO-E anchor. November 21 uses AT + AT-to-DE spread."
        )},
    }
    if identity(manifest) != SNAPSHOT_ID:
        raise ValueError("Rebuilt snapshot identity differs from the recorded snapshot")
    entry["key"] = f"snapshots/{SNAPSHOT_ID}/prices.parquet"
    (output / "manifest.json").write_bytes(canonical({**manifest, "snapshot_id": SNAPSHOT_ID}))
    read_local(output)


def _records(archive: ZipFile) -> dict[str, dict[str, object]]:
    prices: dict[datetime, Decimal] = {}
    records: dict[str, dict[str, object]] = {}
    for version in _versions(archive):
        if not START <= version.interval.astimezone(BERLIN).date() < END:
            continue
        if not version.price.is_finite() or prices.setdefault(version.interval, version.price) != version.price:
            raise ValueError(f"Non-finite or conflicting price at {version.interval}")
        record = version.record()
        records[str(record["version_id"])] = record
    require_quarters(prices, START, END, "Canonical prices")
    return records


def _versions(archive: ZipFile) -> Iterator[PriceVersion]:
    anchors: dict[datetime, PriceVersion] = {}
    for name in sorted(archive.namelist()):
        if name.endswith(".tsv.gz"):
            yield from _entsoe(archive, name, anchors)
        elif name.startswith(("4169_DE_quarterhour_", "historical/")):
            yield from _smard(archive, name)
    receipts = TypeAdapter(list[PublishedPrice]).validate_json(archive.read("nov28.json"))
    for receipt in receipts:
        yield PriceVersion(receipt.interval, receipt.available_at, receipt.price, "nov28.json", "documented")
    spreads = JaoDay.model_validate(_decimal_json(archive, "jao-nov21.json")).data
    require_quarters((row.interval for row in spreads), SPREAD_DAY, SPREAD_DAY + timedelta(days=1), "JAO spreads")
    require_quarters(anchors, SPREAD_DAY, SPREAD_DAY + timedelta(days=1), "ENTSO-E Austrian anchors")
    scheduled = _previous_day_time(SPREAD_DAY, time(15, 50))
    for row in spreads:
        anchor = anchors[row.interval]
        yield PriceVersion(
            row.interval, max(scheduled, anchor.available_at), anchor.price + row.price,
            f"jao-nov21.json + {anchor.source_file}", "assumed",
        )


def _entsoe(archive: ZipFile, name: str, anchors: dict[datetime, PriceVersion]) -> Iterator[PriceVersion]:
    with archive.open(name) as member, gzip.open(member, mode="rt", encoding="utf-8") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            product = row["ContractType"], row["Currency"], row["AreaTypeCode"], row["ResolutionCode"]
            if product != ("Day-ahead", "EUR", "BZN", "PT15M") or row["Sequence"].strip() not in ("", "1"):
                continue
            interval = datetime.fromisoformat(row["DateTime(UTC)"]).replace(tzinfo=UTC)
            updated = datetime.fromisoformat(row["UpdateTime(UTC)"]).replace(tzinfo=UTC)
            price = PriceVersion(interval, updated, Decimal(row["Price[Currency/MWh]"]), name, "documented")
            if row["AreaCode"] == "10Y1001A1001A82H":
                yield price
            if row["AreaMapCode"] == "AT" and interval.astimezone(BERLIN).date() == SPREAD_DAY:
                if anchors.setdefault(interval, price) != price:
                    raise ValueError(f"Conflicting Austrian anchor at {interval}")


def _smard(archive: ZipFile, name: str) -> Iterator[PriceVersion]:
    week = SmardWeek.model_validate(_decimal_json(archive, name))
    created = _from_milliseconds(week.meta_data.created)
    for milliseconds, price in week.series:
        if price is None:
            continue
        interval = _from_milliseconds(milliseconds)
        yield PriceVersion(interval, created, price, name, "documented")
        if not name.startswith("historical/"):
            day = interval.astimezone(BERLIN).date()
            yield PriceVersion(interval, _previous_day_time(day, time(23, 59)), price, name, "assumed")


def _decimal_json(archive: ZipFile, name: str) -> object:
    return json.loads(archive.read(name), parse_float=Decimal)


def _from_milliseconds(milliseconds: int) -> datetime:
    return datetime.fromtimestamp(milliseconds / 1000, UTC)


def _previous_day_time(day: date, clock: time) -> datetime:
    return datetime.combine(day - timedelta(days=1), clock, BERLIN).astimezone(UTC)


if __name__ == "__main__":
    main()
