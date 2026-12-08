"""Collect daily Critical Elements evidence as JSON."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import gzip
import json
import math
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SITE = "https://coppersushi.121gigawatts.org"


def fetch(path):
    request = Request(f"{SITE}{path}", headers={"Accept-Encoding": "gzip"})
    with urlopen(request, timeout=10) as response:
        body = response.read()
    return json.loads(gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def ranking(values):
    return sorted(values.items(), key=lambda item: (
        item[1] is None, item[1] if item[1] is not None else 0, item[0]
    ))


def contributions(interval, rows, zones, reference):
    # Keep the normalized flow-based calculation in sync with market/contributions.ts.
    alpha = interval["alpha"]
    require(alpha is None or number(alpha), "invalid alpha")
    for row in rows:
        require(number(row["shadow_price"]), "invalid shadow price")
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


def interval_evidence(interval, day, index, label, zones, elements, reference):
    require(interval["index"] == index and interval["label"] == label, "interval identity mismatch")
    prices = interval["prices"]
    require(set(prices) == zones and all(map(number, prices.values())), "invalid zonal prices or coverage")
    notes = interval["notes"]
    require(isinstance(notes, list) and all(isinstance(note, str) for note in notes), "invalid attribution notes")
    grouped = defaultdict(list)
    for row in interval["constraints"]:
        grouped[row["eic"]].append(row)

    map_url = f"{SITE}/cnec/{day}?" + urlencode({"interval": index, "reference": reference})
    assets = []
    for eic, rows in grouped.items():
        kinds = {elements.get(str(row["geometry"]), {}).get("kind") for row in rows}
        assets.append({
            "id": eic,
            "name": rows[0]["name"],
            "kind": kinds.pop() if len(kinds) == 1 else None,
            "contributions": ranking(contributions(interval, rows, zones, reference)),
        })

    caps = interval["caps"]
    require(isinstance(caps, list) and len(caps) <= 1, "invalid Polish cap data")
    if caps:
        cap = caps[0]
        require("PL" in zones and number(cap["delta"]) and number(cap["capacity"]), "invalid Polish cap")
        assets.append({
            "id": "cap:PL", "name": cap["name"], "kind": "allocation cap",
            "direction": cap["direction"], "capacity_mw": cap["capacity"],
            "contributions": ranking({
                zone: cap["delta"] * ((zone == "PL") - (reference == "PL"))
                for zone in zones
            }),
        })
    for asset in assets:
        asset["url"] = map_url + "&" + urlencode({"constraint": asset["id"]})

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


def collect(day, reference):
    prefix = f"/data/cnec/v3/{day}"
    manifest = fetch(f"{prefix}/manifest.json")
    generation = manifest["generation"]
    require(manifest["day"] == day, "manifest belongs to another day")
    require(isinstance(generation, str) and generation.isascii() and generation.isalnum(), "invalid generation")
    base = f"{prefix}/{generation}"
    metadata = fetch(f"{base}/metadata.json")
    require(metadata["day"] == day, "metadata belongs to another day")
    labels = metadata["labels"]
    require(isinstance(labels, list) and labels and all(isinstance(label, str) and label for label in labels),
            "invalid interval calendar")
    zone_records = metadata["zones"]
    zones = {record["zone"] for record in zone_records}
    require(len(zones) == len(zone_records) and reference in zones,
            f"invalid zone metadata or unknown reference {reference}")

    def read(item):
        index, label = item
        try:
            interval = fetch(f"{base}/{index}.json")
            return interval_evidence(interval, day, index, label, zones, metadata["elements"], reference)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            return {"index": index, "label": label, "error": str(error)}

    with ThreadPoolExecutor(max_workers=8) as pool:
        intervals = list(pool.map(read, enumerate(labels)))
    return {"day": day, "generation": generation, "reference": reference, "intervals": intervals}


def main():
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
    return int(any("error" in interval for interval in evidence["intervals"]))


if __name__ == "__main__":
    sys.exit(main())
