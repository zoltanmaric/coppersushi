"""Collect daily Critical Elements evidence as JSON."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
import gzip
from http.client import IncompleteRead
import json
import math
from pathlib import Path
import sys
from typing import NotRequired, TypeGuard, TypedDict, TypeVar, cast
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import zlib

SITE = "https://coppersushi.121gigawatts.org"
MISSING_CAP_NOTE = "Poland cap attribution unavailable for this interval."
MARKET_TZ = ZoneInfo("Europe/Brussels")
CONTRACT = Path(__file__).resolve().parents[4] / "coppersushi/frontend/pages/cnec/data/contracts.json"


class Manifest(TypedDict):
    day: str
    generation: str


class Zone(TypedDict):
    zone: str


class Geometry(TypedDict):
    kind: str


class Metadata(TypedDict):
    day: str
    labels: list[str]
    zones: list[Zone]
    elements: dict[str, Geometry]


class Constraint(TypedDict):
    eic: str
    name: str
    geometry: str | None
    shadow_price: float
    ptdfs: dict[str, float]


class Cap(TypedDict):
    name: str
    direction: str
    delta: float
    capacity: float
    shadow_price: float


class Interval(TypedDict):
    index: int
    label: str
    prices: dict[str, float]
    alpha: float | None
    notes: list[str]
    constraints: list[Constraint]
    caps: list[Cap]


class AssetEvidence(TypedDict):
    id: str
    name: str
    kind: str | None
    shadow_price_eur_per_mwh: float
    contributions: list[tuple[str, float | None]]
    url: str
    direction: NotRequired[str]
    capacity_mw: NotRequired[float]


class PriceGap(TypedDict):
    lower: str
    higher: str
    spread: float


class IntervalEvidence(TypedDict):
    index: int
    label: str
    url: str
    notes: list[str]
    prices: list[tuple[str, float]]
    adjacent_gaps: list[PriceGap]
    assets: list[AssetEvidence]


class IntervalFailure(TypedDict):
    index: int
    label: str
    error: str


class RankedConstraint(TypedDict):
    """Daily shadow-price integral and quarters with a positive shadow price."""

    id: str
    name: str
    kind: str | None
    direction: NotRequired[str]
    weighted_shadow_price_eur_per_mw: float
    binding_quarters: int


class DayEvidence(TypedDict):
    day: str
    generation: str
    reference: str
    intervals: list[IntervalEvidence | IntervalFailure]
    shadow_price_leaderboard: list[RankedConstraint] | None


Price = TypeVar("Price", float, float | None)


def fetch(path: str) -> object:
    request = Request(f"{SITE}{path}", headers={"Accept-Encoding": "gzip"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=10) as response:
                body = response.read()
            if body.startswith(b"\x1f\x8b"):
                body = gzip.decompress(body)
            break
        except (IncompleteRead, EOFError, zlib.error, gzip.BadGzipFile) as exc:
            raise OSError(f"{path}: {exc}") from exc
        except (ConnectionResetError, URLError) as exc:
            if attempt == 2 or not isinstance(getattr(exc, "reason", exc), ConnectionResetError):
                raise
    return json.loads(body)


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def number(value: object) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def ranking(values: dict[str, Price]) -> list[tuple[str, Price]]:
    return sorted(values.items(), key=lambda item: (
        item[1] is None, item[1] if item[1] is not None else 0, item[0]
    ))


def contributions(
    interval: Interval, rows: list[Constraint], zones: set[str], reference: str,
) -> dict[str, float | None]:
    # Keep the normalized flow-based calculation in sync with market/contributions.ts.
    alpha = interval["alpha"]
    require(alpha is None or number(alpha), "invalid alpha")
    for row in rows:
        require(number(row["shadow_price"]) and row["shadow_price"] >= 0, "invalid shadow price")
        require(all(number(value) for value in row["ptdfs"].values()), "invalid PTDF")
    return {
        zone: sum(
            -row["shadow_price"] * (row["ptdfs"][zone] - row["ptdfs"][reference]) / alpha
            for row in rows
        ) if alpha and 0 < alpha <= 1 and all(
            zone in row["ptdfs"] and reference in row["ptdfs"] for row in rows
        ) else None
        for zone in zones
    }


def interval_evidence(
    interval: Interval, day: str, index: int, label: str, zones: set[str],
    elements: dict[str, Geometry], reference: str,
) -> IntervalEvidence:
    require(interval["index"] == index and interval["label"] == label, "interval identity mismatch")
    prices = interval["prices"]
    require(set(prices) == zones and all(map(number, prices.values())), "invalid zonal prices or coverage")
    notes = interval["notes"]
    require(isinstance(notes, list) and all(isinstance(note, str) for note in notes), "invalid attribution notes")
    grouped: dict[str, list[Constraint]] = defaultdict(list)
    constraints = interval["constraints"]
    require(isinstance(constraints, list), "invalid constraint list")
    for row in constraints:
        grouped[row["eic"]].append(row)

    map_url = f"{SITE}/cnec/{day}?" + urlencode({"interval": index, "reference": reference})
    assets: list[AssetEvidence] = []
    selection_url = map_url + "&"
    for eic, rows in grouped.items():
        kinds = {elements[key]["kind"] if key in elements else None
                 for key in (str(row["geometry"]) for row in rows)}
        assets.append({
            "id": eic,
            "url": selection_url + urlencode({"constraint": eic}),
            "name": rows[0]["name"],
            "kind": kinds.pop() if len(kinds) == 1 else None,
            "contributions": ranking(contributions(interval, rows, zones, reference)),
            "shadow_price_eur_per_mwh": sum(row["shadow_price"] for row in rows),
        })

    caps = interval["caps"]
    require(isinstance(caps, list) and len(caps) <= 1, "invalid Polish cap data")
    if caps:
        cap = caps[0]
        require("PL" in zones and number(cap["delta"]) and number(cap["capacity"]), "invalid Polish cap")
        require(cap["direction"] in ("import", "export"), "invalid Polish cap direction")
        require(number(cap["shadow_price"]) and cap["shadow_price"] >= 0, "invalid Polish cap shadow price")
        assets.append({
            "id": "cap:PL", "name": cap["name"], "kind": "allocation cap",
            "url": selection_url + urlencode({"constraint": "cap:PL"}),
            "direction": cap["direction"], "capacity_mw": cap["capacity"],
            "shadow_price_eur_per_mwh": cap["shadow_price"],
            "contributions": ranking({
                zone: cap["delta"] * ((zone == "PL") - (reference == "PL"))
                for zone in zones
            }),
        })

    sorted_prices = ranking(prices)
    return {
        "index": index, "label": label, "url": map_url, "notes": notes,
        "prices": sorted_prices,
        "adjacent_gaps": [
            {"lower": lower, "higher": higher, "spread": high - low}
            for (lower, low), (higher, high) in zip(sorted_prices, sorted_prices[1:])
        ],
        "assets": assets,
    }


def validate_metadata(metadata: Metadata, day: str, expected_zones: set[str]) -> None:
    require(metadata["day"] == day, "metadata belongs to another day")
    delivery = date.fromisoformat(day)
    start = datetime.combine(delivery, time.min, MARKET_TZ).astimezone(UTC)
    end = datetime.combine(delivery + timedelta(days=1), time.min, MARKET_TZ).astimezone(UTC)
    quarter = timedelta(minutes=15)
    expected_labels = [
        (start + index * quarter).astimezone(MARKET_TZ).strftime("%a %d %b %Y · %H:%M %Z")
        for index in range((end - start) // quarter)
    ]
    labels = metadata["labels"]
    require(isinstance(labels, list), "invalid interval calendar")
    require(len(labels) == len(expected_labels),
            f"interval calendar has {len(labels)} quarters, expected {len(expected_labels)}")
    for index, (actual, expected) in enumerate(zip(labels, expected_labels)):
        require(actual == expected, f"interval {index} label {actual!r}, expected {expected!r}")

    zone_records = metadata["zones"]
    require(isinstance(zone_records, list), "invalid zone metadata")
    zones = {record["zone"] for record in zone_records}
    missing = sorted(expected_zones - zones)
    unexpected = sorted(zones - expected_zones)
    require(not missing and not unexpected and len(zones) == len(zone_records),
            f"invalid zone coverage (missing: {missing}, unexpected: {unexpected}, "
            f"duplicates: {len(zone_records) - len(zones)})")


def shadow_price_leaderboard(
    intervals: list[IntervalEvidence | IntervalFailure], *, physical_only: bool = False,
) -> list[RankedConstraint] | None:
    totals: dict[tuple[str, str | None], RankedConstraint] = {}
    for interval in intervals:
        if "error" in interval:
            return None
        if MISSING_CAP_NOTE in interval["notes"] and not physical_only:
            return None
        for asset in interval["assets"]:
            shadow_price = asset["shadow_price_eur_per_mwh"]
            if shadow_price == 0 or (physical_only and "direction" in asset):
                continue
            direction = asset.get("direction")
            key = asset["id"], direction
            row = totals.setdefault(key, {
                "id": asset["id"], "name": asset["name"], "kind": asset["kind"],
                "weighted_shadow_price_eur_per_mw": 0.0, "binding_quarters": 0,
            })
            if direction is not None:
                row["direction"] = direction
            row["weighted_shadow_price_eur_per_mw"] += shadow_price * 0.25
            row["binding_quarters"] += 1
    return sorted(totals.values(), key=lambda row: (
        -row["weighted_shadow_price_eur_per_mw"], row["id"], row.get("direction", ""),
    ))


def collect(day: str, reference: str) -> DayEvidence:
    prefix = f"/data/cnec/v3/{day}"
    manifest = cast(Manifest, fetch(f"{prefix}/manifest.json"))
    generation = manifest["generation"]
    require(manifest["day"] == day, "manifest belongs to another day")
    require(isinstance(generation, str) and generation.isascii() and generation.isalnum(), "invalid generation")
    base = f"{prefix}/{generation}"
    metadata = cast(Metadata, fetch(f"{base}/metadata.json"))
    schema = json.loads(CONTRACT.read_text())
    zones = set(schema["$defs"]["ZoneGeometry"]["properties"]["zone"]["enum"])
    validate_metadata(metadata, day, zones)
    require(reference in zones, f"unknown reference {reference}")

    def read(item: tuple[int, str]) -> IntervalEvidence | IntervalFailure:
        index, label = item
        try:
            interval = cast(Interval, fetch(f"{base}/{index}.json"))
            return interval_evidence(interval, day, index, label, zones, metadata["elements"], reference)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            return {"index": index, "label": label, "error": str(error)}

    with ThreadPoolExecutor(max_workers=8) as pool:
        intervals = list(pool.map(read, enumerate(metadata["labels"])))
    return {
        "day": day, "generation": generation, "reference": reference,
        "intervals": intervals, "shadow_price_leaderboard": shadow_price_leaderboard(intervals),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat, help="delivery date (YYYY-MM-DD)")
    parser.add_argument("--reference", default="DE", help="reference bidding zone (default DE)")
    args = parser.parse_args()
    day = args.day.isoformat()
    try:
        evidence = collect(day, args.reference)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"{day}: publication unavailable or invalid for the delivery day: {error}", file=sys.stderr)
        return 1
    print(json.dumps(evidence, ensure_ascii=False, allow_nan=False))
    return int(evidence["shadow_price_leaderboard"] is None)


if __name__ == "__main__":
    sys.exit(main())
