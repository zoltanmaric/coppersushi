from datetime import UTC, datetime, timedelta
import gzip
from http.client import IncompleteRead
from io import BytesIO
import json
from pathlib import Path
import sys
from typing import Never
from urllib.error import URLError
from urllib.request import Request

import pytest

import evidence as ev
import series


def sample(day: str = "2026-12-15", count: int = 96) -> ev.DayEvidence:
    zones = json.loads(ev.CONTRACT.read_text())["$defs"]["ZoneGeometry"]["properties"]["zone"]["enum"]
    start = datetime.fromisoformat(day).replace(tzinfo=ev.MARKET_TZ).astimezone(UTC)
    rows: list[ev.IntervalEvidence | ev.IntervalFailure] = []
    for i in range(count):
        clock = (start + timedelta(minutes=15*i)).astimezone(ev.MARKET_TZ)
        rows.append(ev.IntervalEvidence(index=i, label=clock.strftime("%a %d %b %Y · %H:%M %Z"),
                         prices=[(z, 100.) for z in zones], notes=[], assets=[], url="map", adjacent_gaps=[]))
    return ev.DayEvidence(day=day, generation="a", intervals=rows, reference="DE", shadow_price_leaderboard=[])


def asset(key: str) -> ev.AssetEvidence:
    return ev.AssetEvidence(id=key, kind="line", name=key, url="map", contributions=[], shadow_price_eur_per_mwh=100.)


@pytest.mark.parametrize("day,count", [("2026-03-29", 92), ("2026-10-25", 100)])
def test_calendar(day: str, count: int) -> None:
    data = sample(day, count)
    assert series.summarize(data).count == count
    data["intervals"].pop()
    with pytest.raises(ValueError, match="calendar"):
        series.summarize(data)


def test_comparison() -> None:
    data = sample("2026-12-14")
    rows = series.quarters(data)
    for row, hu, pl in zip(rows[83:85], [471.86, 552.61], [633.49, 284.17]):
        row["prices"] = list((dict(row["prices"]) | {"HU": hu, "PL": pl}).items())
    a, b = map(asset, series.CIRCUITS)
    for i, row in enumerate(rows):
        row["assets"] = [a if i < 80 else b]
    rows[2]["assets"] = [a, b]
    report = series.summarize(data)
    assert report.altheim_quarters == 96
    assert report.handovers == [80]
    assert report.reversals[0] == series.Movement(83, 84, ("HU", "PL"), [471.86, 633.49], [552.61, 284.17], 430.07)
    assert report.prices["PL"].peak_index == 83
    assert report.prices["HU"].low == 100
    assert report.jumps[0].change == 533.49
    later = series.summarize(sample("2026-12-16"))
    later.ranking = report.ranking
    assert set(series.streaks([report, later]).values()) == {1}


def test_repair_and_regression(tmp_path: Path) -> None:
    data = sample()
    rows = series.quarters(data)
    for row in rows[:24]:
        row["notes"] = [ev.MISSING_CAP_NOTE]
    rows[24]["assets"] = [asset("x"), asset("cap:PL") | {"direction": "import"}]
    series.archive(tmp_path, data)
    partial = series.summarize(data)
    assert len(partial.pending) == 24
    assert partial.ranking_scope == "physical only"
    assert [a["id"] for a in partial.ranking] == ["x"]
    assert ev.shadow_price_leaderboard(data["intervals"]) is None
    series.archive(tmp_path, sample() | {"generation": "b"})
    with pytest.raises(ValueError, match="retained"):
        series.archive(tmp_path, data)
    data["intervals"][0] = ev.IntervalFailure(index=0, label=rows[0]["label"], error="reset at source")
    with pytest.raises(ValueError, match="reset at source"):
        series.archive(tmp_path, data)
    folder = tmp_path / data["day"]
    assert json.loads((folder / "current.json").read_text()) == {"generation": "b", "pending": []}
    assert (folder / "a.json").exists()


def test_post_edits(tmp_path: Path) -> None:
    source, target = tmp_path / "input", tmp_path / "posts"
    row = dict(day="2026-12-12", kind="report", text="First", url="https://www.linkedin.com/feed/update/urn:li:activity:123/")
    source.write_text(json.dumps([row]))
    series.sync_posts(target, source)
    source.write_text(json.dumps([row | {"text": "Updated", "url": row["url"]+"?tracking=x"}]))
    series.sync_posts(target, source)
    assert json.loads(target.read_text()) == {row["url"]: row | {"text": "Updated"}}
    edited = row | {"text": "Corrected", "url": "https://www.linkedin.com/posts/a-title-activity-123-Abcd/"}
    source.write_text(json.dumps([edited]))
    series.sync_posts(target, source)
    assert json.loads(target.read_text()) == {row["url"]: edited}
    source.write_text(json.dumps([row | {"kind": "forecast"}]))
    with pytest.raises(ValueError, match="kind conflict"):
        series.sync_posts(target, source)
    assert json.loads(target.read_text()) == {row["url"]: edited}
    source.write_text(json.dumps([row | {"url": "https://www.linkedin.com/posts/a-title/"}]))
    with pytest.raises(ValueError, match="publication ID"):
        series.sync_posts(target, source)
    source.write_text(json.dumps([row | {"kind": "draft"}]))
    with pytest.raises(ValueError):
        series.sync_posts(target, source)


def test_cli(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(series, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["series.py", "2026-12-16", "--since", "2026-12-15"])
    monkeypatch.setattr(ev, "collect", lambda day, ref: sample(day))
    series.main()
    assert len(json.loads(capsys.readouterr().out)["daily"]) == 2


def test_reset_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    failures = iter([URLError(ConnectionResetError()), ConnectionResetError(), ValueError("bad")])
    def fail(*args: object, **kwargs: object) -> Never:
        raise next(failures)
    monkeypatch.setattr(ev, "urlopen", fail)
    with pytest.raises(ValueError, match="bad"):
        ev.fetch("/manifest")


def test_comment_does_not_replace_post(tmp_path: Path) -> None:
    source, target = tmp_path / "input", tmp_path / "posts"
    link = "https://www.linkedin.com/feed/update/urn:li:activity:123/"
    post = dict(day="2026-12-12", kind="report", text="First", url=link)
    comment = post | dict(kind="comment", text="Follow-up", url=link+"?commentUrn=urn:li:comment:(activity:123,456)")
    source.write_text(json.dumps([post, comment]))
    series.sync_posts(target, source)
    assert len(json.loads(target.read_text())) == 2


def test_invalid_history_is_dated_and_excluded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(series, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["series.py", "2026-12-16"])
    monkeypatch.setattr(ev, "collect", lambda day, ref: sample(day))
    data = sample()
    series.archive(tmp_path, data)
    path = tmp_path / data["day"] / "a.json"
    raw = json.loads(path.read_text())
    raw["intervals"][1]["assets"] = [dict(asset("x"), id=[])]
    path.write_text(json.dumps(raw))
    series.main()
    captured = capsys.readouterr()
    assert "2026-12-15" in captured.err and "assets" in captured.err
    result = json.loads(captured.out)
    assert result["failed_dates"] == ["2026-12-15"]
    assert [r["day"] for r in result["daily"]] == ["2026-12-16"]


def test_default_run_rechecks_pending_and_blocks_failed_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(series, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["series.py", "2026-12-16"])
    older = sample()
    series.quarters(older)[0]["notes"] = [ev.MISSING_CAP_NOTE]
    series.archive(tmp_path, older)
    monkeypatch.setattr(ev, "collect", lambda day, ref: sample(day) | {"generation": "b"})
    series.main()
    result = json.loads(capsys.readouterr().out)
    assert [(r["day"], r["generation"], r["pending"]) for r in result["daily"]] == [
        ("2026-12-15", "b", []), ("2026-12-16", "b", []),
    ]
    broken = sample("2026-12-16")
    broken["intervals"][2] = ev.IntervalFailure(index=2, label=broken["intervals"][2]["label"], error="reset at source")
    monkeypatch.setattr(ev, "collect", lambda day, ref: broken)
    with pytest.raises(SystemExit, match="1"):
        series.main()
    captured = capsys.readouterr()
    assert not captured.out
    assert "2026-12-16" in captured.err and "00:30 CET reset at source" in captured.err


def test_truncated_quarter_respects_delivery_date(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(series, "ROOT", tmp_path)
    day = "2026-12-15"
    old = sample(day)
    rows = series.quarters(old)
    rows[0]["notes"] = [ev.MISSING_CAP_NOTE]
    series.archive(tmp_path, old)
    zones = dict(rows[0]["prices"])

    def respond(request: Request, timeout: int) -> BytesIO:
        name = request.full_url.rsplit("/", 1)[1]
        if name == "manifest.json":
            return BytesIO(json.dumps({"day": day, "generation": "b"}).encode())
        if name == "metadata.json":
            return BytesIO(json.dumps({"day": day, "labels": [r["label"] for r in rows],
                "zones": [{"zone": z} for z in zones], "elements": {}}).encode())
        if name == "2.json":
            return BytesIO(gzip.compress(b"{}")[:-4])
        if name == "3.json":
            raise IncompleteRead(b"", 5)
        i = int(name.removesuffix(".json"))
        return BytesIO(json.dumps({"index": i, "label": rows[i]["label"], "prices": zones,
            "alpha": 1.0, "constraints": [], "caps": [], "notes": []}).encode())

    collect = ev.collect
    monkeypatch.setattr(ev, "urlopen", respond)
    monkeypatch.setattr(ev, "collect", lambda d, ref: collect(d, ref) if d == day else sample(d))
    monkeypatch.setattr(sys, "argv", ["series.py", "2026-12-16"])
    series.main()
    captured = capsys.readouterr()
    assert json.loads(captured.out)["failed_dates"] == [day]
    assert "00:30 CET" in captured.err and "2.json" in captured.err
    assert "00:45 CET" in captured.err and "IncompleteRead" in captured.err
    monkeypatch.setattr(sys, "argv", ["series.py", day])
    with pytest.raises(SystemExit, match="1"):
        series.main()
    captured = capsys.readouterr()
    assert not captured.out and "00:30 CET" in captured.err and "2.json" in captured.err
    assert series.publication(tmp_path / day / "current.json")["generation"] == "a"
