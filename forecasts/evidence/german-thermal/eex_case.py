"""Reproduce the July 16 EEX Mannheim outage overlap from public UMM snapshots."""

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ISSUE = datetime.fromisoformat("2026-07-15T09:00:00Z")
DELIVERY = datetime.fromisoformat("2026-07-16T05:00:00Z")
ASSETS = ("11W0-0000-0005-8", "11W0-0000-0006-5", "11W0-0000-0004-B")
FIELDS = (
    "messageID",
    "modified",
    "eventStatus",
    "eventStart",
    "eventStop",
    "facilityName",
    "unitName",
    "biddingZone",
    "fuelType",
    "installedCapacity",
    "availableCapacity",
    "nonAvailableCapacity",
    "unitMeasure",
    "capacityIntervals",
)


def main() -> None:
    """Print the cutoff-eligible events and reconcile the three Mannheim reporting units."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("concerned", type=Path, help="July 2026 concerned-date response")
    parser.add_argument("reported", type=Path, help="July 2026 reported-date response")
    args = parser.parse_args()

    revisions: dict[str, dict[str, Any]] = {}
    receipts = {}
    for mode in ("concerned", "reported"):
        content = getattr(args, mode).read_bytes()
        payload = json.loads(content)
        receipts[mode] = hashlib.sha256(content).hexdigest()
        for values in payload["data"]:
            row = dict(zip(payload["header"], values, strict=True))
            message = row["messageID"]
            if revisions.setdefault(message, row) != row:
                raise ValueError(f"EEX responses differ for {message}")

    latest_at_issue: dict[str, tuple[int, dict[str, Any]]] = {}
    for message, row in revisions.items():
        event, _, revision = message.rpartition("_")
        candidate = int(revision)
        retained_revision, _ = latest_at_issue.get(event, (0, None))
        if datetime.fromisoformat(row["modified"]) <= ISSUE and candidate > retained_revision:
            latest_at_issue[event] = (candidate, row)

    overlaps: dict[str, list[dict[str, Any]]] = {eic: [] for eic in ASSETS}
    for _, row in latest_at_issue.values():
        eic = row["eIC"]
        if eic not in overlaps or row["eventStatus"] != "Active":
            continue
        if datetime.fromisoformat(row["eventStart"]) <= DELIVERY < datetime.fromisoformat(row["eventStop"]):
            overlaps[eic].append({key: row[key] for key in FIELDS})

    for events in overlaps.values():
        events.sort(key=lambda row: row["messageID"])
    print(json.dumps({
        "issue_utc": ISSUE.isoformat(),
        "delivery_utc": DELIVERY.isoformat(),
        "input_sha256": receipts,
        "eligible_active_events_by_eic": overlaps,
        "sum_of_reported_unavailable_mw": {
            eic: round(sum(event["nonAvailableCapacity"] for event in events), 3)
            for eic, events in overlaps.items()
        },
    }, indent=2))


if __name__ == "__main__":
    main()
