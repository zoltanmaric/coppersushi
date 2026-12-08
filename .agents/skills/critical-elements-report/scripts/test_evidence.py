import pytest

from evidence import Constraint, Interval, IntervalEvidence, interval_evidence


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
        "caps": [{"name": "Poland cap", "direction": "export", "delta": -60, "capacity": 0}],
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
