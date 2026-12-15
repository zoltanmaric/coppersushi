"""Compare published delivery days and maintain the private editorial archive."""

import argparse
from contextlib import redirect_stdout
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from itertools import combinations, pairwise
import json
from pathlib import Path
import re
from statistics import mean
import sys
from tempfile import NamedTemporaryFile

import evidence as ev

if TYPE_CHECKING:
    from kedro.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[4] / "data/critical-elements-report"
CIRCUITS = {"11TD2L000000003L", "11TD2L000000004J"}
DAY = timedelta(days=1)


def save(path: Path, value: object) -> None:
    data = json.dumps(value, ensure_ascii=False, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


@dataclass(frozen=True)
class Post:
    """Verified publication, keyed by its permanent LinkedIn link."""

    day: date
    kind: str
    url: str
    text: str

    @classmethod
    def parse(cls, day: str, kind: str, url: str, text: str) -> "Post":
        ev.require(kind in ("report", "forecast", "followup", "comment"), "unknown post kind")
        ev.require(isinstance(text, str) and bool(text.strip()), "empty post")
        parsed = urlsplit(url)
        link = parsed._replace(query="", fragment="").geturl().rstrip("/") + "/"
        ev.require(bool(re.fullmatch(
            r"https://www\.linkedin\.com/(feed/update/urn:li:activity:\d+|posts/[\w-]+)/", link
        )), "expected a permanent post link")
        if kind == "comment":
            comment = parse_qs(parsed.query).get("commentUrn", [""])[0]
            match = re.fullmatch(r"urn:li:comment:\(activity:\d+,(\d+)\)", comment)
            if not match:
                raise ValueError("expected a direct comment link")
            link += "?commentUrn=" + comment
        return cls(date.fromisoformat(day), kind, link, text)


def sync_posts(path: Path, source: Path) -> None:
    rows = json.loads(source.read_text())
    ev.require(isinstance(rows, list) and bool(rows), "expected a list of published posts")
    posts = json.loads(path.read_text()) if path.exists() else {}
    for row in rows:
        post = Post.parse(**row)
        ev.require(post.url not in posts or posts[post.url]["kind"] == post.kind, "publication kind conflict")
        posts[post.url] = asdict(post) | {"day": post.day.isoformat()}
    save(path, posts)


def quarters(day: ev.DayEvidence) -> list[ev.IntervalEvidence]:
    result = []
    errors = []
    for i, q in enumerate(day["intervals"]):
        if "error" in q:
            errors.append(f"{q['label']} {q.get('error')}")
        elif q["index"] != i or set(q["notes"]) - {ev.MISSING_CAP_NOTE}:
            errors.append(f"{q['label']} invalid index or attribution {q['notes']}")
        else:
            result.append(q)
    ev.require(not errors, " | ".join(errors))
    zones = set(json.loads(ev.CONTRACT.read_text())["$defs"]["ZoneGeometry"]["properties"]["zone"]["enum"])
    ev.validate_metadata({"day": day["day"], "labels": [q["label"] for q in result],
                          "zones": [{"zone": z} for z in zones], "elements": {}}, day["day"], zones)
    for q in result:
        prices = dict(q["prices"])
        ev.require(set(prices) == zones and len(q["prices"]) == len(zones)
                   and all(map(ev.number, prices.values())), f"{q['label']} invalid prices")
        for asset in q["assets"]:
            shadow = asset["shadow_price_eur_per_mwh"]
            ev.require(ev.number(shadow) and shadow >= 0, f"{q['label']} invalid shadow price")
    return result


def archive(root: Path, day: ev.DayEvidence) -> None:
    ev.require(date.fromisoformat(day["day"]).isoformat() == day["day"] and day["generation"].isalnum(), "invalid snapshot identity")
    rows = quarters(day)
    pending = [q["index"] for q in rows if ev.MISSING_CAP_NOTE in q["notes"]]
    folder = root / day["day"]
    index = folder / "current.json"
    previous = json.loads(index.read_text()) if index.exists() else None
    if previous and not previous["pending"] and pending:
        raise ValueError(f"{day['generation']} incomplete at {pending}, retained complete snapshot")
    save(folder / (day["generation"] + ".json"), day)
    current = {"generation": day["generation"], "pending": pending}
    if previous and previous["generation"] != day["generation"]:
        print(day["day"], previous, "->", current, file=sys.stderr)
    save(index, current)


@dataclass
class Movement:
    """Prices on both sides of an adjacent-quarter move."""

    start: int
    end: int
    zones: tuple[str, ...]
    before: list[float]
    after: list[float]
    change: float


def movements(rows: list[ev.IntervalEvidence]) -> list[Movement]:
    moves = []
    for a, b in pairwise(rows):
        left, right = dict(a["prices"]), dict(b["prices"])
        for size in (1, 2):
            for zones in combinations(sorted(left), size):
                before = [left[z] for z in zones]
                after = [right[z] for z in zones]
                old = before[0] - sum(before[1:])
                new = after[0] - sum(after[1:])
                if size == 1 or old * new < 0:
                    moves.append(Movement(a["index"], b["index"], zones, before, after, round(new-old, 2)))
    return sorted(moves, key=lambda m: -abs(m.change))


@dataclass
class Prices:
    low: float
    low_index: int
    peak: float
    peak_index: int
    average: float


@dataclass
class Summary:
    """Quarter indices refer to the archived generation for this delivery day."""

    day: str
    generation: str
    count: int
    pending: list[int]
    prices: dict[str, Prices]
    jumps: list[Movement]
    reversals: list[Movement]
    altheim_quarters: int
    handovers: list[int]
    ranking_scope: str
    ranking: list[ev.RankedConstraint]


def summarize(day: ev.DayEvidence) -> Summary:
    rows = quarters(day)
    prices = {}
    for zone, _ in rows[0]["prices"]:
        values = [dict(q["prices"])[zone] for q in rows]
        low, high = min(values), max(values)
        prices[zone] = Prices(low, values.index(low), high, values.index(high), round(mean(values), 2))
    active = [{a["id"] for a in q["assets"] if a["shadow_price_eur_per_mwh"] > 0} & CIRCUITS
              for q in rows]
    handovers = [i for i, (a, b) in enumerate(pairwise(active), 1) if len(a) == len(b) == 1 and a != b]
    pending = [q["index"] for q in rows if ev.MISSING_CAP_NOTE in q["notes"]]
    moves = movements(rows)
    ranking = ev.shadow_price_leaderboard(day["intervals"], physical_only=bool(pending))
    assert ranking is not None
    return Summary(day["day"], day["generation"], len(rows), pending, prices,
                   [m for m in moves if len(m.zones) == 1][:10],
                   [m for m in moves if len(m.zones) == 2][:10],
                   sum(map(bool, active)), handovers, "physical only" if pending else "all", ranking)


def streaks(history: list[Summary]) -> dict[str, int]:
    runs: dict[str, int] = {}
    previous = None
    for report in history:
        delivery = date.fromisoformat(report.day)
        if previous is None or delivery != previous + DAY:
            runs.clear()
        keys = [a["id"] + (":" + a["direction"] if "direction" in a else "") for a in report.ranking]
        if report.altheim_quarters == report.count:
            keys.append("Altheim-Sittling all day")
        runs = {key: runs.get(key, 0) + 1 for key in keys}
        previous = delivery
    return runs


def analyze(days: list[ev.DayEvidence]) -> list[Summary]:
    return [summarize(day) for day in days]


@dataclass
class Comparison:
    daily: list[Summary]
    binding_days: dict[str, int]


def compare(history: list[Summary]) -> Comparison:
    return Comparison(history, streaks(history))


def create_pipeline() -> "Pipeline":
    from kedro.pipeline import Pipeline, node
    return Pipeline([
        node(analyze, "snapshots", "daily"),
        node(compare, "daily", "comparison"),
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--since", type=date.fromisoformat)
    parser.add_argument("--posts", type=Path)
    args = parser.parse_args()
    if args.posts:
        sync_posts(ROOT / "posts.json", args.posts)
    start = args.since or args.day
    ev.require(start <= args.day, "start is after delivery")
    dates = {start + DAY*i for i in range((args.day-start).days+1)}
    for index in ROOT.glob("*/current.json"):
        delivery = date.fromisoformat(index.parent.name)
        if delivery < args.day and json.loads(index.read_text())["pending"]:
            dates.add(delivery)
    failed = set()
    for delivery in sorted(dates):
        print("Checking", delivery, file=sys.stderr)
        try:
            archive(ROOT, ev.collect(delivery.isoformat(), "DE"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(delivery, error, file=sys.stderr)
            if delivery == args.day:
                sys.exit(1)
            failed.add(delivery)
    days = []
    for index in sorted(ROOT.glob("*/current.json")):
        delivery = date.fromisoformat(index.parent.name)
        if delivery <= args.day and delivery not in failed:
            generation = json.loads(index.read_text())["generation"]
            ev.require(generation.isalnum(), "invalid archive generation")
            snapshot = json.loads(index.with_name(generation + ".json").read_text())
            ev.require((snapshot["day"], snapshot["generation"]) == (str(delivery), generation),
                       f"{delivery} archive identity mismatch")
            days.append(snapshot)
    with redirect_stdout(sys.stderr):
        from kedro.io import DataCatalog, MemoryDataset
        from kedro.runner import SequentialRunner
        catalog = DataCatalog({"snapshots": MemoryDataset(data=days)})
        result = SequentialRunner().run(create_pipeline(), catalog)["comparison"].load()
        daily = result.daily
        runs = result.binding_days
    print(json.dumps({"daily": [asdict(d) for d in daily if date.fromisoformat(d.day) >=
                                min(start, args.day - 7*DAY)], "binding_days": runs,
                      "failed_dates": sorted(map(str, failed))}, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
