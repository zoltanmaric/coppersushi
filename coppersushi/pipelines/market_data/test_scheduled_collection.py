"""Exercise the same schedule event, receipt writes and gap decisions used by Lambda."""
from datetime import date, datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import get_args
from urllib.request import Request
from urllib.response import addinfourl
from uuid import uuid4

import pytest

from coppersushi.pipelines.market_data.data_sources import (
    collect_market_editions, market_collection_handler, scheduled_collection,
)
from coppersushi.pipelines.market_data.data_sources.responses import read_response
from coppersushi.pipelines.market_data.data_sources.publisher_cooldown import PublisherCoolingDown
from coppersushi.pipelines.market_data.polling import BERLIN, ScheduledPoll
from coppersushi.pipelines.market_data.response_models import Publisher
from coppersushi.pipelines.market_data.test_market_collection import CollectorS3

FIXTURES = Path(__file__).parent / "fixtures"
FIRST = datetime(2026, 12, 15, 12, 55, tzinfo=BERLIN)
STEP = timedelta(minutes=15)
DAY = date(2026, 12, 16)


def tick(publisher: Publisher, at: datetime) -> ScheduledPoll:
    return ScheduledPoll.model_validate({"scheduled_poll": True, "publisher": publisher, "scheduled_at": at.isoformat()})


def response(name: str, status: int = 200) -> addinfourl:
    headers = Message()
    if status == 429:
        headers["Retry-After"] = "1900"
    return addinfourl(BytesIO((FIXTURES / name).read_bytes()), headers, "https://example.org", status)


@pytest.mark.parametrize("publisher", get_args(Publisher))
def test_release_and_refresh_boundaries(publisher: Publisher) -> None:
    assert DAY not in tick(publisher, FIRST - STEP).days()
    assert tick(publisher, FIRST).days()[0] == DAY
    assert tick(publisher, FIRST).refresh(DAY) == FIRST
    second = tick(publisher, FIRST + STEP)
    assert second.refresh(DAY) == (FIRST if publisher == "epex" else FIRST + STEP)
    assert tick(publisher, FIRST + STEP * 2).refresh(DAY) == second.refresh(DAY)
    assert tick(publisher, FIRST + timedelta(days=1)).refresh(DAY) > FIRST


@pytest.mark.parametrize("day", [date(2026, 3, 29), date(2026, 10, 25)])
def test_retry_keeps_auction_day_across_clock_changes(day: date) -> None:
    at = datetime.combine(day, FIRST.time(), tzinfo=BERLIN)
    assert tick("epex", at - STEP).days()[0] == day
    assert tick("epex", at).days()[0] == day + timedelta(days=1)


def test_discovery_rechecks_stale_window_and_pins_fresh_one(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    pages = iter(["epex_stale_window.html", "epex_window.html"])
    monkeypatch.setattr(scheduled_collection, "urlopen", lambda *a, **k: response(next(pages)))
    # All but one market have already committed in this run.
    prefix = f"market-data/polls/epex/{FIRST.isoformat()}/"
    for day in tick("epex", FIRST).days():
        for zone in scheduled_collection.publisher_scopes("epex"):
            if (day, zone) != (DAY, "DE-LU"):
                store.put_object(Bucket="test", Key=f"{prefix}{day}/{zone}", Body=str(uuid4()).encode(), IfNoneMatch="*")
    bodies = iter(["epex_empty.json", "epex_day.json"])
    monkeypatch.setattr(collect_market_editions, "urlopen", lambda *a, **k: response(next(bodies)))
    def run(at: datetime) -> scheduled_collection.PassResult:
        return scheduled_collection.scheduled_collection(store.client, "test", tick("epex", at), uuid4(), clock=lambda: at)
    assert run(FIRST).awaiting_window
    pending, = run(FIRST + STEP).attempts
    assert pending.outcome == "pending" and pending.diagnostic == "No aggregated curves published"
    assert not run(FIRST + STEP).attempts
    recovered, = run(FIRST + 2 * STEP).attempts
    assert recovered.outcome == "validated" and recovered.rows == 288
    assert read_response(store.client, "test", recovered.attempt_id).body == (FIXTURES / "epex_day.json").read_bytes()
    assert not run(FIRST + 3 * STEP).attempts
    assert len([k for k in store.objects if k.startswith("market-data/editions/")]) == 1


def test_discovery_cooldown_defers_the_whole_publisher(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    calls = []
    def fetch(request: Request, timeout: int) -> addinfourl:
        calls.append(request)
        return response("epex_window.html", 429)
    monkeypatch.setattr(scheduled_collection, "urlopen", fetch)
    def run(at: datetime) -> None:
        scheduled_collection.scheduled_collection(store.client, "test", tick("epex", at), uuid4(), clock=lambda: at)
    with pytest.raises(RuntimeError, match="HTTP 429"):
        run(FIRST)
    with pytest.raises(PublisherCoolingDown):
        run(FIRST + STEP)
    assert len(calls) == 1


def test_scheduler_event_retries_an_incomplete_price_day(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store.client)
    monkeypatch.setattr(collect_market_editions, "urlopen", lambda *a, **k: response("smard_partial_week.json"))
    # Both deliveries are past the SMARD deadline on these historical ticks.
    for slot in (FIRST, FIRST + STEP, FIRST + STEP * 2):
        with pytest.raises(RuntimeError, match="SMARD prices overdue"):
            market_collection_handler.handler(tick("smard", slot.replace(year=2025)).model_dump(mode="json"),
                                              SimpleNamespace(aws_request_id=str(uuid4())))
    assert len([key for key in store.objects if key.startswith("market-data/attempts/")]) == 6


def test_interrupted_pass_resumes_after_last_durable_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    owner = uuid4()
    event = tick("jao", FIRST)
    fetched = []

    def collect(client: object, bucket: str, poll: scheduled_collection.Poll, *args: object,
                **kwargs: object) -> scheduled_collection.AttemptOutcome:
        fetched.append(poll.delivery_day)
        if len(fetched) == 2:
            raise TimeoutError("interrupted during second day")
        return scheduled_collection.AttemptOutcome(**poll.model_dump(), outcome="validated",
                                                   rows=96, completed_at=FIRST)

    monkeypatch.setattr(collect_market_editions, "_collect", collect)
    with pytest.raises(TimeoutError):
        scheduled_collection.scheduled_collection(store.client, "test", event, owner)
    scheduled_collection.scheduled_collection(store.client, "test", event, owner)
    assert fetched == [DAY, FIRST.date(), FIRST.date()]
    duplicate = scheduled_collection.scheduled_collection(store.client, "test", event, uuid4())
    assert duplicate.duplicate and len(fetched) == 3
