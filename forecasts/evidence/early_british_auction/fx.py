"""Recover ECB fixings and screen later database updates at the historical issue cutoff."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

from forecasts.market import cutoff

ECB = "https://data-api.ecb.europa.eu/service/data/EXR/D.GBP.EUR.SP00.A"
DAY = timedelta(days=1)
START = date(2025, 10, 15)
END = date(2026, 10, 1)


def fx_editions(directory: Path) -> dict[date, tuple[date, Decimal]]:
    """Select the previous TARGET working day's rate; screen its first required issue."""
    directory.mkdir(exist_ok=True)
    raw = fetch(directory, "rates", {"startPeriod": "2025-10-01", "endPeriod": "2026-09-29", "includeHistory": "true"})
    rates = _rates(raw)
    required: dict[date, datetime] = {}
    selected = {}
    day = START
    while day < END:
        fixing = _previous_fixing(day - DAY)
        selected[day] = (fixing, rates[fixing])
        required.setdefault(fixing, cutoff(day))
        day += DAY

    # A positive control distinguishes a working revision filter from an empty response on every query.
    first = min(required)
    def changes(fixing: date, after: datetime, name: str) -> dict[date, Decimal]:
        query = {"startPeriod": fixing.isoformat(), "endPeriod": fixing.isoformat(),
                 "updatedAfter": after.isoformat()}
        return _rates(fetch(directory, name, query))

    if changes(first, required[first] - DAY, "positive-control") != {first: rates[first]}:
        raise ValueError("ECB revision-filter positive control failed")

    def check(item: tuple[date, datetime]) -> None:
        fixing, issue = item
        if changes(fixing, issue, fixing.isoformat()):
            raise ValueError(f"ECB fixing {fixing} changed after its first required cutoff {issue}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, _ in enumerate(pool.map(check, required.items()), 1):
            if i % 25 == 0:
                print(f"Verified {i}/{len(required)} ECB fixings", flush=True)
    return selected


def fetch(directory: Path, name: str, query: dict[str, str]) -> bytes:
    """Retain exact API responses and their query, retrieval time and HTTP status."""
    receipt = directory / f"{name}.json"
    body = directory / f"{name}.xml"
    if receipt.exists():
        saved = json.loads(receipt.read_bytes())
        expected_url = requests.Request("GET", ECB, params=query).prepare().url
        if saved["url"] != expected_url or saved["status"] != 200:
            raise ValueError(f"Invalid cached ECB receipt for {name}")
        return body.read_bytes()
    response = requests.get(ECB, params=query, timeout=20)
    (directory / f"{name}.xml").write_bytes(response.content)
    (directory / f"{name}.json").write_text(json.dumps({
        "url": response.url, "status": response.status_code,
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
    }))
    response.raise_for_status()
    return response.content


def _rates(raw: bytes) -> dict[date, Decimal]:
    if not raw:  # ECB returns HTTP 200 with an empty body for no updated observations.
        return {}
    root = ET.fromstring(raw)
    if root.tag.split("}")[-1] != "GenericData":
        raise ValueError("Expected an ECB GenericData response")
    result = {}
    for obs in root.findall(".//{*}Obs"):
        period = obs.find("{*}ObsDimension")
        value = obs.find("{*}ObsValue")
        if period is None or value is None:
            raise ValueError("Incomplete ECB observation")
        fixing = date.fromisoformat(period.attrib["value"])
        rate = Decimal(value.attrib["value"])
        if fixing in result or not rate.is_finite() or rate <= 0:
            raise ValueError(f"Ambiguous or invalid ECB fixing {fixing}")
        result[fixing] = rate
    return result


def _previous_fixing(issue_day: date) -> date:
    day = issue_day - DAY
    while True:
        holiday = (day.month, day.day) in {(1, 1), (5, 1), (12, 25), (12, 26)}
        if day.weekday() < 5 and not holiday and day not in {date(2026, 4, 3), date(2026, 4, 6)}:
            return day
        day -= DAY
