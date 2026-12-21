"""Exercise the same schedule event, receipt writes and gap decisions used by Lambda."""
from datetime import date, datetime, timedelta
from email.message import Message
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import get_args
from urllib.request import Request
from urllib.response import addinfourl
from uuid import UUID, uuid4

import pytest

from coppersushi.pipelines.market_data.data_sources import (
    collect_market_editions, market_collection_handler, scheduled_collection,
)
from coppersushi.pipelines.market_data.data_sources.responses import read_response, save_diagnostic
from coppersushi.pipelines.market_data.data_sources.publisher_cooldown import PublisherCoolingDown
from coppersushi.pipelines.market_data.polling import BERLIN, ScheduledPoll
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, Poll, Publisher
from coppersushi.pipelines.market_data.data_sources.market_incident_evidence import read_evidence
from coppersushi.pipelines.market_data.test_market_incident_evidence import event_fixture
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


@pytest.mark.parametrize("lose_ack", [False, True])
def test_discovery_rechecks_stale_window_and_pins_fresh_one(monkeypatch: pytest.MonkeyPatch, lose_ack: bool) -> None:
    store = CollectorS3()
    pages = iter(["epex_stale_window.html", "epex_window.html"])
    monkeypatch.setattr(scheduled_collection, "urlopen", lambda *a, **k: response(next(pages)))
    # All but one market have already committed in this run.
    for day in tick("epex", FIRST).possible_days():
        prefix = scheduled_collection._prefix(tick("epex", FIRST), day)
        for zone in scheduled_collection.publisher_scopes("epex"):
            if (day, zone) != (DAY, "DE-LU"):
                store.put_object(Bucket="test", Key=prefix + zone, Body=str(uuid4()).encode(), IfNoneMatch="*")
    bodies = iter(["epex_empty.json", "epex_day.json"])
    monkeypatch.setattr(collect_market_editions, "urlopen", lambda *a, **k: response(next(bodies)))
    def run(at: datetime) -> scheduled_collection.PassResult:
        return scheduled_collection.scheduled_collection(store.client, "test", tick("epex", at), uuid4(), clock=lambda: at)
    assert run(FIRST).awaiting_window
    pending, = run(FIRST + STEP).attempts
    assert pending.outcome == "pending" and pending.diagnostic == "No aggregated curves published"
    assert not run(FIRST + STEP).attempts
    if lose_ack:
        store.lose_ack = "/editions/"
        with pytest.raises(RuntimeError, match="lost S3 acknowledgement"):
            run(FIRST + 2 * STEP)
    else:
        recovered, = run(FIRST + 2 * STEP).attempts
        assert recovered.outcome == "validated" and recovered.rows == 288
        assert read_response(store.client, "test", recovered.attempt_id).body == (FIXTURES / "epex_day.json").read_bytes()
    assert not run(FIRST + 3 * STEP).attempts
    assert len([k for k in store.objects if k.startswith("market-data/editions/")]) == 1
    assert len([k for k in store.objects if k.startswith("market-data/attempts/")]) == 2


def test_overlapping_ticks_finish_the_same_edition(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    store = CollectorS3()
    first = tick("epex", FIRST)
    monkeypatch.setattr(scheduled_collection, "urlopen", lambda *a, **k: response("epex_window.html"))
    for day in first.days():
        for zone in scheduled_collection.publisher_scopes("epex"):
            if (day, zone) != (DAY, "DE-LU"):
                store.put_object(Bucket="test", Key=scheduled_collection._prefix(first, day) + zone,
                                 Body=str(uuid4()).encode(), IfNoneMatch="*")

    def run(at: datetime) -> dict:
        return market_collection_handler._scheduled(store.client, "test", tick("epex", at), uuid4())

    def overlap(request: Request, timeout: int) -> addinfourl:
        monkeypatch.setattr(collect_market_editions, "urlopen", lambda *a, **k: response("epex_day.json"))
        assert run(FIRST + STEP)["status"] == "complete"
        return response("epex_day.json")

    monkeypatch.setattr(collect_market_editions, "urlopen", overlap)
    delayed = run(FIRST)
    assert delayed["status"] == "complete"
    prefix = scheduled_collection._prefix(first, DAY)
    assert store.objects[prefix + "DE-LU"] == store.objects[prefix + "selected/DE-LU"]
    winner, = delayed["edition_attempt_ids"]
    assert store.objects[prefix + "DE-LU"] == winner.encode()
    assert delayed["attempt_ids"] != [winner]
    assert f"market-data/editions/v1/{DAY}/{winner}.parquet" in store.objects
    assert caplog.text.count(f"edition_attempt_id={winner}") == 2
    assert len([k for k in store.objects if "/editions/" in k]) == 1
    assert len([k for k in store.objects if "/attempts/" in k]) == 2


def test_external_cooldown_mid_batch_cannot_report_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    event = tick("entsoe", FIRST)
    pause = uuid4()

    def collected(client: object, bucket: str, poll: Poll, *args: object, **kwargs: object) -> AttemptOutcome:
        def blocked(*args: object) -> None:
            raise PublisherCoolingDown(event.publisher, FIRST + STEP, pause)
        monkeypatch.setattr(collect_market_editions, "check_ready", blocked)
        return AttemptOutcome(**poll.model_dump(), outcome="validated", rows=96, completed_at=FIRST)

    monkeypatch.setattr(collect_market_editions, "_collect", collected)
    with pytest.raises(scheduled_collection.CoverageOverdue) as error:
        market_collection_handler._scheduled(store.client, "test", event, uuid4())
    gap, = scheduled_collection.CoverageReport.model_validate_json(str(error.value)).gaps
    assert gap.delivery_day == FIRST.date() and gap.attempt == pause
    assert scheduled_collection._prefix(event, DAY) + "AT" in store.objects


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

    def collect(client: object, bucket: str, poll: Poll, *args: object,
                **kwargs: object) -> AttemptOutcome:
        fetched.append(poll.delivery_day)
        if len(fetched) == 2:
            raise TimeoutError("interrupted during second day")
        return AttemptOutcome(**poll.model_dump(), outcome="validated",
                                                   rows=96, completed_at=FIRST)

    monkeypatch.setattr(collect_market_editions, "_collect", collect)
    with pytest.raises(TimeoutError):
        scheduled_collection.scheduled_collection(store.client, "test", event, owner)
    scheduled_collection.scheduled_collection(store.client, "test", event, owner)
    assert fetched == [DAY, FIRST.date(), FIRST.date()]
    duplicate = scheduled_collection.scheduled_collection(store.client, "test", event, uuid4())
    assert duplicate.duplicate and len(fetched) == 3


def test_unfinished_throttle_survives_scheduled_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store.client)
    monkeypatch.setattr(collect_market_editions, "urlopen", lambda *a, **k: response("epex_empty.json", 429))
    store.lose_ack = "/attempts/"
    event = tick("jao", FIRST).model_dump(mode="json")
    invocation = SimpleNamespace(aws_request_id=str(uuid4()))
    with pytest.raises(RuntimeError, match="lost S3 acknowledgement"):
        market_collection_handler.handler(event, invocation)
    with pytest.raises(RuntimeError, match="Unfinished archive write"):
        market_collection_handler.handler(event, invocation)


@pytest.mark.parametrize("with_failure", [False, True])
def test_overdue_discovery_retains_individual_failures(with_failure: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    overdue_tick = tick("epex", FIRST + timedelta(hours=6))
    event = event_fixture("collector_failure_event.json")
    detail = event["detail"]
    detail["timestamp"] = overdue_tick.scheduled_at.isoformat()
    owner = UUID(detail["requestContext"]["requestId"])
    failures = []
    if with_failure:
        failed = AttemptOutcome(attempt_id=uuid4(), publisher="epex", delivery_day=overdue_tick.possible_days()[-1],
                                zone="SE4", dataset="day_ahead_auction_curves", completed_at=overdue_tick.scheduled_at,
                                invocation_id=owner, outcome="failed", rows=0, diagnostic="parse_response: malformed")
        save_diagnostic(store.client, "test", failed)
        failures.append(failed)
    result = scheduled_collection.PassResult(attempts=tuple(failures), awaiting_window=True)
    monkeypatch.setattr(market_collection_handler, "scheduled_collection", lambda *args: result)
    with pytest.raises(scheduled_collection.CoverageOverdue) as error:
        market_collection_handler._scheduled(store.client, "test", overdue_tick, owner)
    detail["requestPayload"] = overdue_tick.model_dump(mode="json")
    detail["requestContext"]["functionArn"] = detail["requestContext"]["functionArn"].replace("entsoe", "epex")
    event["resources"] = [detail["requestContext"]["functionArn"]]
    detail["responsePayload"] = {"errorType": "CoverageOverdue", "errorMessage": str(error.value)}
    evidence = read_evidence(store.client, "test", event)
    assert len(evidence) == 21 + int(with_failure)
    assert sum(e.delivery_day == DAY for e in evidence) == 21
    if with_failure:
        assert evidence[-1].zone == "SE4"
        assert str(failures[0].attempt_id) in (evidence[-1].diagnostic or "")


def test_smard_cooldown_reports_tomorrow_at_the_first_tick_after_1400() -> None:
    store = CollectorS3()
    before = tick("smard", FIRST + 4 * STEP)
    after = tick("smard", FIRST + 5 * STEP)
    key = scheduled_collection._prefix(before, FIRST.date()) + "DE-LU"
    store.put_object(Bucket="test", Key=key, Body=str(uuid4()).encode(), IfNoneMatch="*")
    pause = uuid4()
    scheduled_collection.overdue(store.client, "test", before, cooldown=pause)
    with pytest.raises(scheduled_collection.CoverageOverdue) as error:
        scheduled_collection.overdue(store.client, "test", after, cooldown=pause)
    gap, = scheduled_collection.CoverageReport.model_validate_json(str(error.value)).gaps
    assert (gap.delivery_day, gap.zones, gap.attempt) == (DAY, ("DE-LU",), pause)


@pytest.mark.parametrize("fixture", ["smard_partial_week.json", "empty"])
def test_missing_correction_retries_without_delivery_alarm(fixture: str, monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    earlier = tick("smard", FIRST.replace(month=11, day=29, hour=18, minute=10))
    later = tick("smard", earlier.local + 2 * STEP)
    for day in earlier.days():
        key = scheduled_collection._prefix(earlier, day) + "DE-LU"
        store.put_object(Bucket="test", Key=key, Body=str(uuid4()).encode(), IfNoneMatch="*")

    def fetch(request: Request, timeout: int) -> addinfourl:
        if fixture == "empty":
            return addinfourl(BytesIO(b'{"series":[]}'), Message(), request.full_url, 200)
        return response(fixture)

    monkeypatch.setattr(collect_market_editions, "urlopen", fetch)
    for at in (later.local, later.local + STEP):
        result = scheduled_collection.scheduled_collection(store.client, "test", tick("smard", at),
                                                           uuid4(), clock=lambda: at)
        attempt, = result.attempts
        assert attempt.outcome == "pending"
        assert attempt.rows == (0 if fixture == "empty" else 1)


def test_blocked_revision_does_not_reopen_delivery_coverage() -> None:
    store = CollectorS3()
    earlier = tick("entsoe", FIRST.replace(hour=18, minute=10))
    later = tick("entsoe", earlier.local + 2 * STEP)
    prefix = scheduled_collection._prefix(earlier, DAY)
    assert prefix != scheduled_collection._prefix(later, DAY)
    for zone in scheduled_collection.publisher_scopes("entsoe"):
        key = prefix + ("selected/" if zone == "AT" else "") + zone
        store.put_object(Bucket="test", Key=key, Body=str(uuid4()).encode(), IfNoneMatch="*")
    with pytest.raises(scheduled_collection.CoverageOverdue) as error:
        scheduled_collection.overdue(store.client, "test", later, cooldown=uuid4())
    gaps = scheduled_collection.CoverageReport.model_validate_json(str(error.value)).gaps
    assert [gap.zones for gap in gaps if gap.delivery_day == DAY] == [("AT",)]


def test_overdue_cooldown_skips_completed_scopes() -> None:
    store = CollectorS3()
    event = tick("jao", FIRST + timedelta(hours=6))
    key = scheduled_collection._prefix(event, DAY) + "CORE"
    store.put_object(Bucket="test", Key=key, Body=str(uuid4()).encode(), IfNoneMatch="*")
    with pytest.raises(scheduled_collection.CoverageOverdue) as error:
        scheduled_collection.overdue(store.client, "test", event, cooldown=uuid4())
    gap, = scheduled_collection.CoverageReport.model_validate_json(str(error.value)).gaps
    assert gap.delivery_day == FIRST.date() and gap.zones == ("CORE",)


def test_oldest_gap_is_retried_until_it_leaves_the_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    pages = iter(["epex_stale_window.html", "epex_window.html"])
    monkeypatch.setattr(scheduled_collection, "urlopen", lambda *a, **k: response(next(pages)))
    event = tick("epex", FIRST)
    oldest = event.possible_days()[-1]
    old_prefix = scheduled_collection._prefix(event, oldest)
    for day in event.possible_days():
        prefix = scheduled_collection._prefix(event, day)
        for zone in scheduled_collection.publisher_scopes("epex"):
            if (day, zone) != (oldest, "SE4"):
                store.put_object(Bucket="test", Key=prefix + zone, Body=str(uuid4()).encode(), IfNoneMatch="*")
    monkeypatch.setattr(collect_market_editions, "urlopen", lambda *a, **k: response("epex_empty.json"))
    attempt, = scheduled_collection.scheduled_collection(store.client, "test", event, uuid4()).attempts
    assert (attempt.delivery_day, attempt.zone, attempt.outcome) == (oldest, "SE4", "failed")
    scheduled_collection.scheduled_collection(store.client, "test", tick("epex", FIRST + STEP), uuid4())
    expired = scheduled_collection.CoverageGap.model_validate_json(store.objects[old_prefix + "expired.json"])
    assert expired.delivery_day == oldest and expired.zones == ("SE4",)


def test_interrupted_discovery_cannot_hide_behind_its_own_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    store = CollectorS3()
    event = tick("epex", FIRST)
    owner = uuid4()
    monkeypatch.setattr(scheduled_collection, "urlopen", lambda *a, **k: response("epex_window.html", 429))
    write = scheduled_collection.put_once
    def interrupt(*args: object, **kwargs: object) -> None:
        raise TimeoutError("discovery archive interrupted")
    monkeypatch.setattr(scheduled_collection, "put_once", interrupt)
    with pytest.raises(TimeoutError):
        market_collection_handler._scheduled(store.client, "test", event, owner)
    monkeypatch.setattr(scheduled_collection, "put_once", write)
    with pytest.raises(RuntimeError, match="Unfinished archive write"):
        market_collection_handler._scheduled(store.client, "test", event, owner)
