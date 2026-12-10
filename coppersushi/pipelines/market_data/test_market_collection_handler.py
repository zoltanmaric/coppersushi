from typing import Any
from coppersushi.pipelines.market_data.edition_models import PriceRow
from coppersushi.pipelines.market_data.response_models import Publisher
from email.message import Message
from typing import Never
from pytest import MonkeyPatch
from datetime import UTC, date, datetime, timedelta
from functools import partial
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request
from urllib.response import addinfourl
from uuid import UUID, uuid4

import pytest

from coppersushi.pipelines.market_data.data_sources import collect_market_editions, market_collection_handler
from coppersushi.pipelines.market_data.data_sources.editions import read_editions
from coppersushi.pipelines.market_data.data_sources.prices import resolve_day
from coppersushi.pipelines.market_data.resolution import FORECAST_POLICY, PublishedPrice
from coppersushi.pipelines.market_data.data_sources.responses import read_day_diagnostics, read_invocation_failures
from coppersushi.pipelines.market_data.test_editions import DAY, previous_public_edition
from coppersushi.pipelines.market_data.test_market_collection import CollectorS3, _retry_after_headers

from coppersushi.pipelines.market_data.data_sources.market_collection_handler import PollRequest


def test_scheduler_resolves_local_day_from_scheduled_instant_at_dst_change() -> None:
    request = PollRequest.model_validate({"publisher": "entsoe", "scheduled_at": "2026-10-24T22:30Z", "day_offset": 1})
    assert request.day() == date(2026, 10, 26)


@pytest.mark.parametrize("malformed_first", [True, False])
def test_retry_during_cooldown_reports_its_own_actionable_failure(monkeypatch: pytest.MonkeyPatch,
                                                                 malformed_first: bool) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setenv("ENTSOE_API_TOKEN", "test-key")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store)
    zones = ["DE-LU", "AT"] if malformed_first else ["AT"]
    requested: list[str] = []

    def respond(req: Request, timeout: int) -> addinfourl:
        requested.append(req.full_url)
        if malformed_first and len(requested) == 1:
            fixture = Path(__file__).parent / "fixtures" / "entsoe_missing_resolution.xml"
            return addinfourl(BytesIO(fixture.read_bytes()), Message(), req.full_url, 200)
        raise HTTPError(req.full_url, 429, "throttled", _retry_after_headers(), BytesIO())

    monkeypatch.setattr(collect_market_editions, "urlopen", respond)
    event = {"publisher": "entsoe", "delivery_day": DAY.isoformat(), "zones": zones}
    invocation = SimpleNamespace(aws_request_id=str(uuid4()))
    if malformed_first:
        with pytest.raises(RuntimeError, match="resolution"):
            market_collection_handler.handler(event, invocation)
        diagnostics = read_day_diagnostics(store.client, "test", DAY, datetime.now(UTC) + timedelta(seconds=1))
        malformed, = [record for record in diagnostics if record.zone == "DE-LU"]
        with pytest.raises(RuntimeError) as retry:
            market_collection_handler.handler(event, invocation)
        assert str(malformed.attempt_id) in str(retry.value)
        assert "resolution" in str(retry.value)
        assert "HTTP 429" not in str(retry.value)
    else:
        assert market_collection_handler.handler(event, invocation)["status"] == "deferred"
        assert market_collection_handler.handler(event, invocation)["status"] == "deferred"

    unrelated = SimpleNamespace(aws_request_id=str(uuid4()))
    assert market_collection_handler.handler(event, unrelated)["status"] == "deferred"
    assert len(requested) == len(zones)


@pytest.mark.parametrize("failed_prefix", ["market-data/attempts/", "market-data/outcomes/"])
def test_cooldown_retry_reports_unfinished_archive_attempt(monkeypatch: pytest.MonkeyPatch, failed_prefix: str) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setenv("ENTSOE_API_TOKEN", "test-key")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store)
    requests = []

    def throttle(req: Request, timeout: int) -> None:
        requests.append(req.full_url)
        raise HTTPError(req.full_url, 429, "throttled", _retry_after_headers(), BytesIO())

    put = store.put_object

    def fail_archive_write(**request: Any) -> None:
        if request["Key"].startswith(failed_prefix):
            raise OSError("archive unavailable")
        put(**request)

    monkeypatch.setattr(collect_market_editions, "urlopen", throttle)
    monkeypatch.setattr(store, "put_object", fail_archive_write)
    event = {"publisher": "entsoe", "delivery_day": DAY.isoformat(), "zones": ["DE-LU"]}
    invocation = SimpleNamespace(aws_request_id=str(uuid4()))
    with pytest.raises(RuntimeError, match="archive unavailable") as initial:
        market_collection_handler.handler(event, invocation)
    cooldown, = (key for key in store.objects if "/cooldowns/" in key)
    attempt = cooldown.rsplit("/", 1)[1]
    assert attempt in str(initial.value)
    for _ in range(2):
        with pytest.raises(RuntimeError, match=attempt):
            market_collection_handler.handler(event, invocation)
    assert market_collection_handler.handler(event, SimpleNamespace(aws_request_id=str(uuid4())))["status"] == "deferred"
    assert len(requests) == 1


def _smard_poll(monkeypatch: pytest.MonkeyPatch, delivery: str, received: datetime, status: int, body: bytes) -> tuple[CollectorS3, dict[str, str], SimpleNamespace]:
    store = CollectorS3()
    store.now = received
    invocation = SimpleNamespace(aws_request_id=str(uuid4()))
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store)
    monkeypatch.setattr(market_collection_handler, "collect_day",
                        partial(collect_market_editions.collect_day, clock=lambda: received))
    monkeypatch.setattr(collect_market_editions, "urlopen",
                        lambda req, timeout: addinfourl(BytesIO(body), Message(), req.full_url, status))
    event = {"publisher": "smard", "delivery_day": delivery}
    return store, event, invocation


@pytest.mark.parametrize(("observed", "count"), [
    ("2026-10-24T11:59:59Z", 1),    # A partial response before the deadline.
    ("2026-10-24T12:00:00Z", 100),  # All quarters of the 25-hour delivery day.
])
def test_smard_published_prices_reach_consumer(monkeypatch: MonkeyPatch, observed: str, count: int) -> None:
    received = datetime.fromisoformat(observed)
    first = datetime(2026, 10, 24, 22, tzinfo=UTC)
    series = [[int((first + timedelta(minutes=15 * i)).timestamp()) * 1000, i] for i in range(count)]
    store, event, invocation = _smard_poll(monkeypatch, "2026-10-25", received, 200,
                                           json.dumps({"series": series}).encode())
    day = date.fromisoformat(event["delivery_day"])
    key = f"data/forecasts/editions/{day}.json"
    store.put_object(Bucket="test", Key=key, Body=previous_public_edition(day), IfNoneMatch="*")
    result = market_collection_handler.handler(event, invocation)
    attempt, = result["attempt_ids"]
    day = date.fromisoformat(event["delivery_day"])
    cutoff = received + timedelta(seconds=1)
    assert read_day_diagnostics(store.client, "test", day, cutoff) == []
    prices = resolve_day(store.client, "test", day, ("DE-LU",), cutoff, FORECAST_POLICY)
    public = json.loads(store.objects[key])
    assert [p["actual"] for p in public["points"]] == list(range(count)) + [None] * (100 - count)
    assert [datetime.fromisoformat(p["utc"]) for p in public["points"]] == [
        first + timedelta(minutes=15 * i) for i in range(100)
    ]
    assert len(prices) == 100
    published = [price for price in prices if isinstance(price, PublishedPrice)]
    assert [price.price for price in published] == list(range(count))
    assert {str(price.evidence[0].attempt_id) for price in published} == {attempt}


@pytest.mark.parametrize(("delivery", "observed", "status", "body", "expected"), [
    ("2026-11-30", "2026-11-29T12:59:59Z", 404, b"", "pending"),
    ("2026-11-30", "2026-11-29T13:00:00Z", 404, b"", "HTTP 404"),
    ("2026-08-03", "2026-08-02T11:59:59Z", 404, b"", "pending"),
    ("2026-08-03", "2026-08-02T12:00:00Z", 404, b"", "HTTP 404"),
    ("2026-12-01", "2026-11-30T12:30:00Z", 404, b"", "HTTP 404"),
    ("2026-11-30", "2026-11-29T12:30:00Z", 503, b"", "HTTP 503"),
    ("2026-11-30", "2026-11-29T12:30:00Z", 404, b"unexpected", "HTTP 404"),
    ("2026-11-30", "2026-11-29T13:00:00Z", 200, None, "missing 95 intervals"),
])
def test_smard_publication_window(monkeypatch: MonkeyPatch, delivery: str, observed: str, status: int, body: bytes | None, expected: str) -> None:
    if body is None:
        body = (Path(__file__).parent / "fixtures" / "smard_partial_week.json").read_bytes()
    received = datetime.fromisoformat(observed)
    store, event, invocation = _smard_poll(monkeypatch, delivery, received, status, body)
    if expected == "pending":
        assert market_collection_handler.handler(event, invocation)["status"] == "pending"
    else:
        with pytest.raises(RuntimeError, match=expected):
            market_collection_handler.handler(event, invocation)
    day = date.fromisoformat(delivery)
    record, = read_day_diagnostics(store.client, "test", day, received + timedelta(seconds=1))
    failures = read_invocation_failures(store.client, "test", day, UUID(invocation.aws_request_id))
    if expected == "pending":
        assert record.diagnostic is not None
        assert record.outcome == "pending" and "HTTP 404" in record.diagnostic
        assert failures == []
        assert not any(key.startswith("market-data/outcomes/") for key in store.objects)
    else:
        assert record.diagnostic is not None
        assert record.outcome == "failed" and expected in record.diagnostic
        assert failures == [record]
    if status == 200:
        (edition, rows), = read_editions(store.client, "test", day, received + timedelta(seconds=1))
        assert edition.receipt.attempt_id == record.attempt_id
        assert all(isinstance(row, PriceRow) for row in rows)
        assert [row.price for row in rows if isinstance(row, PriceRow)] == [20.5]


def test_overdue_smard_diagnostic_survives_publication_failure(monkeypatch: MonkeyPatch) -> None:
    received = datetime.fromisoformat("2026-11-29T13:00:00Z")
    body = (Path(__file__).parent / "fixtures" / "smard_partial_week.json").read_bytes()
    store, event, invocation = _smard_poll(monkeypatch, "2026-11-30", received, 200, body)

    def fail(*args: Any) -> Never:
        raise OSError("hosting unavailable")

    monkeypatch.setattr(collect_market_editions, "refresh_edition", fail)
    with pytest.raises(RuntimeError, match=r"missing 95 intervals.*hosting unavailable"):
        market_collection_handler.handler(event, invocation)
    record, = read_day_diagnostics(store.client, "test", date.fromisoformat(event["delivery_day"]),
                                   received + timedelta(seconds=1))
    assert record.diagnostic is not None and "missing 95 intervals" in record.diagnostic


@pytest.mark.parametrize(("publisher", "zone", "first_failure", "suppress"), [
    ("entsoe", "DE-LU", "timeout", True),
    ("entsoe", "DE-LU", "gateway", True),
    ("entsoe", "DE-LU", "mixed_gateway", False),
    ("entsoe", "DE-LU", "wrong_status", False),
    ("entsoe", "DE-LU", "bad_gateway_body", False),
    ("entsoe", "DE-LU", "nonstandard_json", False),
    ("entsoe", "DE-LU", "duplicate_key", False),
    ("jao", "CORE", "gateway", False),
    ("entsoe", "DE-LU", "malformed", False),
    ("entsoe", "DE-LU", "connection", False),
    ("entsoe", "DE-LU", "credentials", False),
    ("entsoe", "DE-LU", "archive", False),
    ("entsoe", "DE-LU", "marker_write", False),
    ("entsoe", "DE-LU", "marker_list", False),
    ("jao", "CORE", "timeout", True),
    ("jao", "CORE", "malformed", False),
    ("jao", "CORE", "archive", False),
    ("smard", "DE-LU", "timeout", False),
    ("electricity_maps", "DE-LU", "timeout", False),
])
def test_only_proven_upstream_read_timeouts_across_all_executions_can_be_silenced(monkeypatch: MonkeyPatch, publisher: Publisher, zone: str, first_failure: str, suppress: bool) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_MARKET_ASYNC_ATTEMPTS", "3")
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setenv("ENTSOE_API_TOKEN", "test-key")
    monkeypatch.setenv("ELECTRICITY_MAPS_API_KEY", "test-key")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store)
    index = 0
    invocation = SimpleNamespace(aws_request_id=str(uuid4()))
    event: dict[str, object] = {"publisher": publisher, "delivery_day": DAY.isoformat()}
    if publisher != "jao":
        event["zones"] = [zone]

    def respond(req: Request, timeout: float) -> addinfourl:
        if index == 0:
            if first_failure in {"gateway", "mixed_gateway", "wrong_status", "bad_gateway_body", "nonstandard_json", "duplicate_key"}:
                fixture = "entsoe_gateway_mixed.json" if first_failure == "mixed_gateway" else "entsoe_gateway_timeout.json"
                if first_failure in {"nonstandard_json", "duplicate_key"}:
                    fixture = f"entsoe_gateway_{first_failure}.json"
                body = (Path(__file__).parent / "fixtures" / fixture).read_bytes()
                if first_failure == "bad_gateway_body":
                    body = body.rstrip() + b" " * 512 + b"malformed"
                status = 527 if first_failure == "wrong_status" else 599
                raise HTTPError(req.full_url, status, "gateway error", Message(), BytesIO(body))
            if first_failure == "malformed":
                return addinfourl(BytesIO(b"<malformed"), Message(), req.full_url, 200)
            if first_failure == "connection":
                from urllib.error import URLError
                raise URLError(TimeoutError("connection timeout"))
        raise TimeoutError("read timed out")

    request = collect_market_editions._REQUEST[publisher]
    def build_request(*args: Any) -> Request:
        if index == 0 and first_failure == "credentials":
            raise TimeoutError("credentials store timed out")
        return request(*args)

    put = store.put_object
    def archive(**kwargs: Any) -> None:
        if first_failure == "marker_write" and kwargs["Key"].startswith("market-data/timeout-only-executions/"):
            raise OSError("marker storage unavailable")
        if index == 0 and first_failure == "archive":
            raise TimeoutError("archive write timed out")
        put(**kwargs)

    paginate = store.paginate
    def list_archive(**kwargs: str) -> list[dict[str, list[dict[str, str | datetime]]]]:
        if index == 0 and first_failure == "marker_list" and kwargs["Prefix"].startswith("market-data/timeout-only-executions/"):
            raise OSError("marker listing unavailable")
        return paginate(**kwargs)

    monkeypatch.setattr(store, "paginate", list_archive)
    monkeypatch.setattr(store, "put_object", archive)
    monkeypatch.setitem(collect_market_editions._REQUEST, publisher, build_request)
    monkeypatch.setattr(collect_market_editions, "urlopen", respond)
    for index in range(3):
        with pytest.raises(RuntimeError) as failed:
            market_collection_handler.handler(event, invocation)
        assert isinstance(failed.value, market_collection_handler.PublisherReadTimeoutOnly) == (
            index == 2 and suppress
        )
    diagnostics = read_day_diagnostics(store.client, "test", DAY, datetime.now(UTC) + timedelta(seconds=1))
    assert diagnostics[-1].transport_failure == "upstream_read_timeout"
    assert {(record.publisher, record.zone) for record in diagnostics} == {(publisher, zone)}
    if first_failure == "marker_list":
        assert "Verified timeout-only executions: 2/3" in str(failed.value)
    if first_failure == "marker_write":
        assert "marker storage unavailable" in str(failed.value) and str(invocation.aws_request_id) in str(failed.value)
        assert all(str(record.attempt_id) in str(failed.value) for record in diagnostics)
    if first_failure == "archive":
        assert str(invocation.aws_request_id) in str(failed.value)
    if suppress:
        assert len(diagnostics) == 3 and all(str(record.attempt_id) in str(failed.value) for record in diagnostics)


@pytest.mark.parametrize("final_status", [408, 429])
def test_alert_identifies_earlier_failure_for_recovered_zone(monkeypatch: MonkeyPatch, final_status: int) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_MARKET_ASYNC_ATTEMPTS", "3")
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setenv("ENTSOE_API_TOKEN", "test-key")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store)
    responses = iter([527, 408, 200, 408, 200, final_status])

    def respond(req: Request, timeout: float) -> addinfourl:
        status = next(responses)
        if status == 408:
            raise TimeoutError("read timed out")
        if status == 429:
            raise HTTPError(req.full_url, status, "throttled", _retry_after_headers(), BytesIO())
        if status == 527:
            raise HTTPError(req.full_url, status, "unknown gateway failure", Message(), BytesIO())
        return addinfourl(BytesIO(b"<Publication_MarketDocument><type>A44</type></Publication_MarketDocument>"),
                          Message(), req.full_url, status)

    monkeypatch.setattr(collect_market_editions, "urlopen", respond)
    event = {"publisher": "entsoe", "delivery_day": DAY.isoformat(), "zones": ["BE", "HR"]}
    invocation = SimpleNamespace(aws_request_id=str(uuid4()))
    for _ in range(3):
        with pytest.raises(RuntimeError) as failed:
            market_collection_handler.handler(event, invocation)
    assert type(failed.value) is RuntimeError
    current, earlier = str(failed.value).split(". Earlier attempts: ")
    assert "HR attempt" in current and "BE attempt" not in current
    assert "BE attempt" in earlier and "HTTP 527" in earlier
    first_be = earlier.split("BE attempt ", 1)[1].split(":", 1)[0]
    assert first_be in current.splitlines()[0].removeprefix(market_collection_handler.FAILURE_ATTEMPTS_PREFIX).split(",")


@pytest.mark.parametrize("evidence_error", ["incomplete_body", "failed_read", "failed_history"])
def test_alert_keeps_zone_failures_when_timeout_evidence_is_unavailable(monkeypatch: MonkeyPatch, evidence_error: str) -> None:
    store = CollectorS3()
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test")
    monkeypatch.setenv("ENTSOE_API_TOKEN", "test-key")
    monkeypatch.setattr(market_collection_handler.boto3, "client", lambda service: store)
    statuses = iter([599, 527])

    class StalledBody(BytesIO):
        def read(self, size: int | None = -1) -> Never:
            raise TimeoutError("no response body")

    def respond(req: Request, timeout: float) -> Never:
        status = next(statuses)
        body = StalledBody() if status == 599 and evidence_error == "incomplete_body" else BytesIO()
        raise HTTPError(req.full_url, status, "gateway error", Message(), body)

    def fail_read(*args: object, **kwargs: object) -> Never:
        raise OSError("archive unavailable")

    if evidence_error == "failed_read":
        monkeypatch.setattr(market_collection_handler, "read_response", fail_read)
    elif evidence_error == "failed_history":
        monkeypatch.setattr(market_collection_handler, "read_invocation_failures", fail_read)
    monkeypatch.setattr(collect_market_editions, "urlopen", respond)
    event = {"publisher": "entsoe", "delivery_day": DAY.isoformat(), "zones": ["BE", "HR"]}
    with pytest.raises(RuntimeError) as failed:
        market_collection_handler.handler(event, SimpleNamespace(aws_request_id=str(uuid4())))
    assert type(failed.value) is RuntimeError
    message = str(failed.value)
    for zone, status in (("BE", 599), ("HR", 527)):
        assert f"{DAY} {zone} attempt" in message and f"HTTP {status}" in message
    assert ("no response body" if evidence_error == "incomplete_body" else "archive unavailable") in message
