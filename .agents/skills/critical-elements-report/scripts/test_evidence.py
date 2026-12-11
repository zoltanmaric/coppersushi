import json
import sys
from datetime import datetime, timedelta
from typing import cast

from re import escape

import pytest

import evidence
from evidence import MARKET_TZ, Constraint, Interval, IntervalEvidence, Metadata, interval_evidence, shadow_price_leaderboard, validate_metadata


@pytest.fixture
def interval() -> Interval:
    constraint: Constraint = {
        "eic": "line",
        "name": "Example line",
        "geometry": "1",
        "shadow_price": 100,
        "ptdfs": {"CZ": 0.4, "PL": 0.1, "DE": 0.4},
    }
    return {
        "index": 0, "label": "00:00 CET", "alpha": 0.5,
        "prices": {"CZ": 100, "PL": 130, "DE": 100},
        "notes": ["Example attribution note"],
        "constraints": [constraint, {**constraint, "shadow_price": 50}],
        "caps": [{"name": "Poland cap", "direction": "export", "delta": -60, "capacity": 0, "shadow_price": 60}],
    }


def make_evidence(interval: Interval) -> IntervalEvidence:
    return interval_evidence(
        interval, "2026-12-08", 0, "00:00 CET", {"CZ", "DE", "PL"},
        {"1": {"kind": "line"}}, "CZ",
    )


def test_ranks_prices_and_groups_signed_contributions(interval: Interval) -> None:
    result = make_evidence(interval)
    assert result["prices"] == [("CZ", 100), ("DE", 100), ("PL", 130)]
    assert result["adjacent_gaps"][-1] == {"lower": "DE", "higher": "PL", "spread": 30}
    assert result["notes"] == ["Example attribution note"]
    line, cap = result["assets"]
    assert line["kind"] == "line"
    assert dict(line["contributions"]) == pytest.approx({"CZ": 0, "DE": 0, "PL": 90})
    assert dict(cap["contributions"]) == {"CZ": 0, "DE": 0, "PL": -60}
    assert cap["url"].endswith("interval=0&reference=CZ&constraint=cap%3APL")


def test_missing_ptdf_is_distinct_from_zero(interval: Interval) -> None:
    del interval["constraints"][0]["ptdfs"]["PL"]
    line = make_evidence(interval)["assets"][0]
    assert dict(line["contributions"]) == {"CZ": 0, "DE": 0, "PL": None}


def test_missing_alpha_leaves_cap_contribution_available(interval: Interval) -> None:
    interval["alpha"] = None
    line, cap = make_evidence(interval)["assets"]
    assert dict(line["contributions"]) == {"CZ": None, "DE": None, "PL": None}
    assert dict(cap["contributions"]) == {"CZ": 0, "DE": 0, "PL": -60}


def test_rejects_malformed_constraint_list(interval: Interval) -> None:
    malformed = cast(Interval, {**interval, "constraints": {}})
    with pytest.raises(ValueError, match="invalid constraint list"):
        make_evidence(malformed)


def metadata_for_day(day: str, count: int, start_label: str) -> Metadata:
    start = datetime.strptime(start_label, "%a %d %b %Y %H:%M %z")
    return {
        "day": day,
        "labels": [
            (start + timedelta(minutes=15 * index)).astimezone(MARKET_TZ).strftime("%a %d %b %Y · %H:%M %Z")
            for index in range(count)
        ],
        "zones": [{"zone": "DE"}, {"zone": "PL"}],
        "elements": {},
    }


def test_checks_repeated_quarter_hours_and_rejects_truncation() -> None:
    data = metadata_for_day("2026-10-25", 100, "Sat 24 Oct 2026 22:00 +0000")
    assert data["labels"][8:13:4] == [
        "Sun 25 Oct 2026 · 02:00 CEST", "Sun 25 Oct 2026 · 02:00 CET",
    ]
    validate_metadata(data, data["day"], {"DE", "PL"})
    data["labels"].pop(12)
    with pytest.raises(ValueError, match="99 quarters, expected 100"):
        validate_metadata(data, data["day"], {"DE", "PL"})


def test_rejects_missing_zone_and_wrong_calendar_label() -> None:
    data = metadata_for_day("2026-03-29", 92, "Sat 28 Mar 2026 23:00 +0000")
    validate_metadata(data, data["day"], {"DE", "PL"})
    data["zones"].pop()
    with pytest.raises(ValueError, match=escape("missing: ['PL']")):
        validate_metadata(data, data["day"], {"DE", "PL"})
    data["labels"][8] = "Sun 29 Mar 2026 · 02:00 CET"
    with pytest.raises(ValueError, match="interval 8 label"):
        validate_metadata(data, data["day"], {"DE", "PL"})


def test_leaderboard_weights_all_quarters_and_keeps_cap_directions_separate(interval: Interval) -> None:
    first = make_evidence(interval)
    interval["caps"] = [{**interval["caps"][0], "direction": "import", "delta": 20, "shadow_price": 20}]
    second = make_evidence(interval)
    leaderboard = shadow_price_leaderboard([first, second])
    assert leaderboard is not None
    assert [(row["id"], row.get("direction"), row["weighted_shadow_price_eur_per_mw"],
             row["binding_quarters"]) for row in leaderboard] == [
        ("line", None, 75.0, 2), ("cap:PL", "export", 15.0, 1), ("cap:PL", "import", 5.0, 1),
    ]
    assert shadow_price_leaderboard([first, {"index": 1, "label": "00:15 CET", "error": "missing"}]) is None


def test_leaderboard_withholds_ranking_for_unpublished_cap_attribution(interval: Interval) -> None:
    complete = make_evidence(interval)
    interval["caps"] = []
    interval["notes"] = ["Poland cap attribution unavailable for this interval."]
    provisional = make_evidence(interval)
    assert provisional["notes"] == interval["notes"]
    assert shadow_price_leaderboard([complete, provisional]) is None

def test_cli_reports_pending_cap_quarter(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    day = "2026-03-29"
    metadata = metadata_for_day(day, 92, "Sat 28 Mar 2026 23:00 +0000")
    prefix = f"/data/cnec/v3/{day}"
    schema = json.loads(evidence.CONTRACT.read_text())
    zones = schema["$defs"]["ZoneGeometry"]["properties"]["zone"]["enum"]
    metadata["zones"] = [{"zone": zone} for zone in zones]
    note = "Poland cap attribution unavailable for this interval."

    def fetch(path: str) -> object:
        if path == f"{prefix}/manifest.json":
            return {"day": day, "generation": "fixture"}
        if path == f"{prefix}/fixture/metadata.json":
            return metadata
        index = int(path.rsplit("/", 1)[1].removesuffix(".json"))
        return {
            "index": index, "label": metadata["labels"][index],
            "prices": dict.fromkeys(zones, 100.0), "alpha": 1.0,
            "constraints": [], "caps": [], "notes": [note] if index == 3 else [],
        }

    monkeypatch.setattr(evidence, "fetch", fetch)
    monkeypatch.setattr(sys, "argv", ["evidence.py", day])
    assert evidence.main() == 1
    output = json.loads(capsys.readouterr().out)
    assert output["shadow_price_leaderboard"] is None
    assert len(output["intervals"]) == 92
    assert output["intervals"][3]["index"] == 3
    assert output["intervals"][3]["notes"] == [note]
