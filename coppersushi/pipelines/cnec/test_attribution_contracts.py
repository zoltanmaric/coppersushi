"""Validate the external boundaries without network requests or rate-limit sleeps."""
from typing import Any, Never
from pytest import MonkeyPatch
from pathlib import Path

import json

import pandas as pd
import pytest
from pandera.errors import SchemaError
from pydantic import ValidationError

from coppersushi.pipelines.market_day import MarketDay
from coppersushi import REPO
from coppersushi.pipelines.data_model.cnec_attribution import AlphaFactor
from coppersushi.pipelines.cnec.data_sources import cnec_attribution as source

FIXTURE = REPO / "coppersushi/pipelines/cnec/testdata/cnec-attribution"
CASES = json.loads((FIXTURE / "alpha-records.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_api_fields_are_required_numbers(case: dict[str, Any]) -> None:
    if case["valid"]:
        assert AlphaFactor.model_validate(case["record"]).alphaFactor == case["record"]["alphaFactor"]
    else:
        with pytest.raises(ValidationError):
            AlphaFactor.model_validate(case["record"])


@pytest.mark.parametrize("case", [c for c in CASES if not c["valid"]], ids=lambda c: c["name"])
def test_invalid_feed_raises(monkeypatch: MonkeyPatch, tmp_path: Path, case: dict[str, Any]) -> None:
    feeds = json.loads((FIXTURE / "inputs.json").read_text())["feeds"]
    responses = dict(zip(["alphaFactor", "allocationConstraint", "netPos", "DA_PL_AC"], feeds.values()))
    responses["alphaFactor"] = [case["record"]]
    monkeypatch.setattr(source.jao, "day_dir", lambda _: tmp_path)
    monkeypatch.setattr(source.jao, "_get", lambda endpoint, *args, **kwargs: responses[endpoint])
    monkeypatch.setattr(source.cache, "publish", lambda *args: pytest.fail("incomplete cache published"))
    with pytest.raises(ValidationError):
        source.load_day(MarketDay.on("2026-09-12"), refresh=True)


def test_empty_feeds_are_supported_missing_data(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(source.jao, "day_dir", lambda _: tmp_path)
    monkeypatch.setattr(source.jao, "_get", lambda *args, **kwargs: [])
    frame = source.load_day(MarketDay.on("2026-09-12"), refresh=True)
    assert len(frame) == 96
    assert frame.drop(columns="interval").isna().all().all()




def test_invalid_cached_table_raises(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    frame = pd.read_csv(FIXTURE / "missing-context.csv").drop(columns="alpha")
    frame.to_csv(tmp_path / "attribution.csv", index=False)
    calls: list[str] = []
    monkeypatch.setattr(source.jao, "day_dir", lambda _: tmp_path)
    def fetch_invalid(endpoint: str, *args: Any, **kwargs: Any) -> list[Any]:
        calls.append(endpoint)
        return []
    monkeypatch.setattr(source.jao, "_get", fetch_invalid)
    with pytest.raises(SchemaError):
        source.load_day(MarketDay.on("2026-09-12"))
    assert not calls


@pytest.mark.parametrize("stage", ["request", "transformation"])
def test_loader_does_not_hide_failures(monkeypatch: MonkeyPatch, tmp_path: Path, stage: str) -> None:
    def broken(*args: Any, **kwargs: Any) -> Never:
        raise RuntimeError("unexpected failure")
    monkeypatch.setattr(source.jao, "day_dir", lambda _: tmp_path)
    monkeypatch.setattr(source.jao, "_get", broken if stage == "request" else lambda *args, **kwargs: [])
    if stage == "transformation":
        monkeypatch.setattr(source.cnec_attribution, "context", broken)
    with pytest.raises(RuntimeError, match="unexpected failure"):
        source.load_day(MarketDay.on("2026-09-12"), refresh=True)




def test_loader_uses_market_day_boundaries_on_clock_change(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    day = MarketDay.on("2026-10-25")
    windows = []
    def fetch(endpoint: str, start: Any, end: Any, **kwargs: Any) -> list[Any]:
        windows.append((start, end))
        return []
    monkeypatch.setattr(source.jao, "day_dir", lambda _: tmp_path)
    monkeypatch.setattr(source.jao, "_get", fetch)
    frame = source.load_day(day, refresh=True)
    assert len(frame) == 100
    assert windows == [(day.start_time_utc, day.end_time_utc)] * 4
    assert (windows[0][1] - windows[0][0]).total_seconds() == 25 * 3600
