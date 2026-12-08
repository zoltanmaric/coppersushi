"""Collect public pre-auction evidence for a Core delivery day."""
import argparse
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
import gzip
import json
import math
from statistics import median
import sys
import time as clock
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Brussels")
HOUR = timedelta(hours=1)
QUARTER = HOUR / 4
DAY = timedelta(days=1)
BASE = "https://publicationtool.jao.eu/core/api/data/"


def midnight(day):
    return datetime.combine(day, time.min, ZONE).astimezone(UTC)


def stamps(start, end, step):
    while start < end:
        yield start
        start += step


def instant(text):
    timestamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if timestamp.utcoffset() is None:
        raise ValueError(f"Missing UTC offset in {text}")
    return timestamp.astimezone(UTC)


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"Expected finite number, received {value!r}")
    return value


def fetch(endpoint, start, end, sources):
    url = BASE + endpoint + "?" + urlencode({
        "FromUtc": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "ToUtc": end.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "Take": 100000})
    sources.append(url)
    try:
        with urlopen(url, timeout=90) as response:
            payload = response.read()
        if payload.startswith(b"\x1f\x8b"):
            payload = gzip.decompress(payload)
        data = json.loads(payload)
        rows = data["data"]
        if data.get("rejected") or not isinstance(rows, list):
            raise ValueError(str(data.get("messages")))
        if endpoint != "allocationConstraint" and data["totalRows"] != len(rows):
            raise ValueError("Incomplete JAO page")
        if any(not start <= instant(row["dateTimeUtc"]) < end for row in rows):
            raise ValueError("Timestamp outside requested window")
        return rows
    except Exception as error:
        raise RuntimeError(f"{url}: {error}") from error
    finally:
        clock.sleep(1.5)


def physical(row, eic_field, name_field):
    return row[eic_field] not in (None, "", "NA") and not row[name_field].startswith(
        ("External Constraint", "Equality Constraint"))


def domain(hour, sources):
    rows = fetch("finalComputation", hour, hour + QUARTER, sources)
    if not rows:
        raise ValueError(f"No final domain for {hour.isoformat()}")
    selected = {}
    for row in rows:
        if row["presolved"] is not True or not physical(row, "cneEic", "cneName"):
            continue
        key = (row["cneEic"], row["direction"], row["contName"])
        candidate = (number(row["ram"]), row["cneName"].strip())
        if key in selected and selected[key] != candidate:
            raise ValueError(f"Ambiguous domain row at {hour}: {key}")
        selected[key] = candidate
    return selected


def report(args):
    first = midnight(args.history_end - args.history_days * DAY)
    end = midnight(args.history_end)
    frequency = Counter()
    denominator = Counter(t.astimezone(ZONE).hour for t in stamps(first, end, QUARTER))
    sources = []
    for a in stamps(first, end, 2 * DAY):
        rows = fetch("activeFbConstraints", a, min(a + 2 * DAY, end), sources)
        hits = {(instant(r["dateTimeUtc"]), r["cnecEic"], r["direction"]) for r in rows
                if physical(r, "cnecEic", "cnecName") and number(r["shadowPrice"]) > 0}
        frequency.update((t.astimezone(ZONE).hour, e, direction) for t, e, direction in hits)

    start = midnight(args.delivery)
    stop = midnight(args.delivery + DAY)
    caps = fetch("allocationConstraint", start, stop, sources)
    by_time = {instant(r["dateTimeUtc"]): r for r in caps}
    if set(by_time) != set(stamps(start, stop, QUARTER)) or len(caps) != len(by_time):
        raise ValueError(f"Incomplete or duplicated Polish limit intervals for {args.delivery}")
    past = defaultdict(list)
    sampled = Counter()
    for day in args.sample_dates:
        for t in stamps(midnight(day), midnight(day + DAY), HOUR):
            h = t.astimezone(ZONE).hour
            if h in args.hours:
                for key, (ram, _) in domain(t, sources).items():
                    past[h, key].append(ram)
                sampled[h] += 1
    hours = []
    for t in stamps(start, stop, HOUR):
        h = t.astimezone(ZONE).hour
        if h not in args.hours:
            continue
        candidates = []
        for key, (ram, name) in domain(t, sources).items():
            eic, direction, contingency = key
            values = past[h, key]
            typical = median(values) if values else None
            candidates.append(dict(element=name, eic=eic, direction=direction, contingency=contingency,
                                   ram_mw=ram, asset_direction_binding_quarters=frequency[h, eic, direction],
                                   matching_samples=len(values), median_ram_mw=typical,
                                   percent_below_median=round(100*(1-ram/typical), 1) if typical and typical > 0 else None))
        candidates.sort(key=lambda c: -c["asset_direction_binding_quarters"])
        limits = [dict(local=q.astimezone(ZONE).isoformat(), export_mw=number(by_time[q]["limitUp_PL"]),
                       import_mw=number(by_time[q]["limitDown_PL"])) for q in stamps(t, t+HOUR, QUARTER)]
        hours.append(dict(local=t.astimezone(ZONE).isoformat(), historical_quarters=denominator[h],
                          sampled_domains=sampled[h], physical_candidates=candidates, polish_limits=limits))
    return dict(delivery=str(args.delivery), retrieved_at=datetime.now(UTC).isoformat(),
                history_start=str(first.astimezone(ZONE).date()), history_end_exclusive=str(args.history_end),
                sample_dates=list(map(str,args.sample_dates)), sources=sources, hours=hours)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("delivery", type=date.fromisoformat)
    parser.add_argument("--hours", type=int, choices=range(24), nargs="+", default=range(24))
    parser.add_argument("--history-days", type=int, default=30)
    parser.add_argument("--history-end", type=date.fromisoformat, help="Exclusive local date (default: delivery date)")
    parser.add_argument("--sample-dates", type=date.fromisoformat, nargs="+",
                        help="Historical final domains for RAM medians (default: same weekday 1–4 weeks earlier)")
    args = parser.parse_args()
    args.history_end = args.history_end or args.delivery
    args.sample_dates = sorted(set(args.sample_dates or [args.delivery - n*7*DAY for n in range(1,5)]))
    if args.history_days < 1 or args.history_end > args.delivery or max(args.sample_dates) >= args.delivery:
        parser.error("Use positive history length and strictly earlier evidence dates")
    if args.history_end - args.history_days*DAY < date(2025,10,1):
        parser.error("Binding frequency requires quarter-hour delivery from 2025-10-01")
    try:
        print(json.dumps(report(args), ensure_ascii=False))
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
