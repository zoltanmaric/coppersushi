from typing import Any, Literal
from typing import Never
from pytest import MonkeyPatch
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from coppersushi.pipelines.market_data.data_sources import market_incident_evidence
from coppersushi.pipelines.market_data.data_sources.editions import publish_edition
from coppersushi.pipelines.market_data.data_sources.market_collection_handler import _current_failure_message
from coppersushi.pipelines.market_data.data_sources.market_incident_evidence import read_evidence
from coppersushi.pipelines.market_data.data_sources.responses import save_diagnostic, save_response
from coppersushi.pipelines.market_data.edition_models import PriceRow, SpreadRow
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, AuctionZone, Poll, Publisher
from coppersushi.pipelines.market_data.test_editions import ArchiveS3
from coppersushi.pipelines.market_day import MarketDay

DAY = date(2026, 11, 20)
FAILED_AT = datetime(2026, 11, 19, 10, 13, 30, tzinfo=UTC)
PUBLISHED_AT = datetime(2026, 11, 19, 10, 14, tzinfo=UTC)
INVOCATION = UUID("c1b31989-447d-4559-9031-a99d7d48e3d6")
ATTEMPT = UUID("8720953a-d49b-4c72-8667-7228d9887b13")
ETAG = "4ced3e9694b9300c33cbb87c7e35842a"


class VersionedArchive(ArchiveS3):
    def get_object(self, **request: Any) -> dict[str, Any]:
        version = request.pop("VersionId", None)
        response = super().get_object(**request)
        return {
            **response, "ETag": f'"{ETAG}"',
            **({"VersionId": version} if version is not None else {}),
        }


def event_fixture(name: str) -> dict[str, Any]:
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def archive_failure(store: VersionedArchive, *, zone: AuctionZone = "DE-LU", attempt: UUID = ATTEMPT, at: datetime = FAILED_AT) -> AttemptOutcome:
    outcome = AttemptOutcome(attempt_id=attempt, invocation_id=INVOCATION, publisher="entsoe",
                             zone=zone, delivery_day=DAY, dataset="day_ahead_auction_prices",
                             completed_at=at, outcome="failed", rows=0,
                             diagnostic="HTTP 527: provider-private-response")
    save_diagnostic(store.client, "test", outcome)
    return outcome


def test_exhaustion_uses_archived_final_attempts_and_safe_facts() -> None:
    store = VersionedArchive()
    earlier = archive_failure(store, zone="AT", attempt=uuid4(), at=FAILED_AT - timedelta(minutes=1))
    latest = archive_failure(store)
    event = event_fixture("collector_failure_event.json")

    (failure,) = read_evidence(store.client, "test", event)

    assert (failure.publisher, failure.delivery_day, failure.zone) == ("entsoe", DAY, "DE-LU")
    assert failure.observed_at == FAILED_AT and failure.evidence_id == str(INVOCATION)
    assert failure.diagnostic is not None
    assert str(ATTEMPT) in failure.diagnostic and "HTTP 527" in failure.diagnostic
    assert "invocation count: 3" in failure.diagnostic
    assert "provider-private-response" not in failure.diagnostic and str(earlier.attempt_id) not in failure.diagnostic


def test_cooldown_exhaustion_uses_latest_referenced_attempt_per_zone() -> None:
    store = VersionedArchive()
    older = archive_failure(store, attempt=uuid4(), at=FAILED_AT - timedelta(minutes=1))
    latest = archive_failure(store)
    another = archive_failure(store, zone="AT", attempt=uuid4())
    event = event_fixture("collector_failure_event.json")
    event["detail"]["responsePayload"]["errorMessage"] = _current_failure_message([older, latest, another])

    by_zone = {evidence.zone: evidence for evidence in read_evidence(store.client, "test", event)}

    assert set(by_zone) == {"DE-LU", "AT"}
    assert by_zone['DE-LU'].diagnostic is not None
    assert str(latest.attempt_id) in by_zone["DE-LU"].diagnostic
    assert str(older.attempt_id) not in by_zone["DE-LU"].diagnostic
    assert by_zone['AT'].diagnostic is not None
    assert str(another.attempt_id) in by_zone["AT"].diagnostic


@pytest.mark.parametrize("archive_available", [True, False])
def test_unverified_attempt_falls_back_to_requested_scope(monkeypatch: MonkeyPatch, archive_available: bool) -> None:
    if not archive_available:
        def unavailable(*_: object) -> Never:
            raise TimeoutError("private archive error")

        monkeypatch.setattr(market_incident_evidence, "read_invocation_failures", unavailable)
    event = event_fixture("collector_failure_event.json")

    failures = read_evidence(VersionedArchive().client, "test", event)

    assert {failure.zone for failure in failures} == {"DE-LU", "AT"}
    for failure in failures:
        assert failure.observed_at == datetime(2026, 11, 19, 10, 14, 0, 503000, tzinfo=UTC)
        assert failure.evidence_id == str(INVOCATION)
        assert failure.diagnostic is not None
        assert "Affected scopes are uncertain" in failure.diagnostic
        assert "private" not in failure.diagnostic


def test_jao_crash_uses_core_and_does_not_leak_response_payload() -> None:
    event = event_fixture("collector_failure_event.json")
    event["resources"][0] = event["resources"][0].replace("entsoe", "jao")
    detail = event["detail"]
    detail["requestContext"]["functionArn"] = detail["requestContext"]["functionArn"].replace("entsoe", "jao")
    detail["requestPayload"]["publisher"] = "jao"
    detail["responsePayload"] = {"errorType": "Sandbox.Timedout", "errorMessage": "private traceback"}

    (failure,) = read_evidence(VersionedArchive().client, "test", event)

    assert (failure.publisher, failure.zone) == ("jao", "CORE")
    assert failure.diagnostic is not None
    assert "Affected scopes are uncertain" in failure.diagnostic
    assert "private traceback" not in failure.diagnostic


def test_truncated_attempt_header_cannot_claim_an_exact_scope() -> None:
    store = VersionedArchive()
    archive_failure(store)
    event = event_fixture("collector_failure_event.json")
    payload = event["detail"]["responsePayload"]
    payload["errorMessage"] = payload["errorMessage"].splitlines()[0]

    assert {failure.zone for failure in read_evidence(store.client, "test", event)} == {"DE-LU", "AT"}


def test_destination_rejects_collector_mismatch() -> None:
    event = event_fixture("collector_failure_event.json")
    event["detail"]["requestPayload"]["publisher"] = "electricity_maps"
    with pytest.raises(ValueError, match="Collector function does not match"):
        read_evidence(VersionedArchive().client, "test", event)


@pytest.mark.parametrize(("publisher", "zone", "day", "interval_count"), [
    ("smard", "DE-LU", date(2026, 3, 29), 92),
    ("entsoe", "AT", date(2026, 10, 25), 100),
    ("electricity_maps", "DE-LU", date(2025, 3, 30), 23),
    ("jao", "CORE", date(2026, 11, 20), 96),
])
def test_recovery_requires_all_delivery_intervals(publisher: Publisher, zone: AuctionZone | Literal["CORE"], day: date, interval_count: int) -> None:
    store = VersionedArchive()
    store.now = PUBLISHED_AT
    grid = MarketDay.on(day).market_time_units()
    assert len(grid) == interval_count
    rows: list[PriceRow | SpreadRow]
    if publisher == "jao":
        rows = [SpreadRow(interval=interval, origin="DE-LU", destination=destination, difference=Decimal("3"))
                for interval, destination in zip(grid, ["AT", "CZ"] * (len(grid) // 2), strict=True)]
    else:
        rows = [PriceRow(interval=interval, zone=zone, price=Decimal("30")) for interval in grid]
    event = event_fixture("edition_created_event.json")

    for observations in ([], rows[:-1], rows):
        poll = Poll(attempt_id=uuid4(), publisher=publisher, zone=zone, delivery_day=day,
                    dataset="day_ahead_border_spreads" if publisher == "jao" else "day_ahead_auction_prices")
        receipt = save_response(store.client, "test", poll, b"synthetic response", received_at=FAILED_AT, http_status=200)
        publish_edition(store.client, "test", receipt, observations)
        event["detail"]["object"]["key"] = f"market-data/editions/v1/{day}/{receipt.attempt_id}.parquet"
        evidence = read_evidence(store.client, "test", event)
        if len(observations) < interval_count:
            assert evidence == ()
        else:
            (recovery,) = evidence
            assert recovery.kind == "complete" and recovery.observed_at == PUBLISHED_AT
            assert (recovery.publisher, recovery.zone, recovery.delivery_day) == (publisher, zone, day)
            assert recovery.evidence_id == str(receipt.attempt_id)
            assert recovery.diagnostic is not None
            assert str(interval_count) in recovery.diagnostic


def test_created_event_verifies_bucket_and_object_identity() -> None:
    store = VersionedArchive()
    store.now = PUBLISHED_AT
    poll = Poll(attempt_id=ATTEMPT, publisher="smard", zone="DE-LU", delivery_day=DAY,
                dataset="day_ahead_auction_prices")
    receipt = save_response(store.client, "test", poll, b"synthetic response", received_at=FAILED_AT, http_status=200)
    publish_edition(store.client, "test", receipt, [])
    event = event_fixture("edition_created_event.json")
    event["detail"]["object"]["version-id"] = "test-edition-version"
    assert read_evidence(store.client, "test", event) == ()

    event["detail"]["object"]["etag"] = "different-edition"
    with pytest.raises(ValueError, match="does not match the edition object"):
        read_evidence(store.client, "test", event)
    with pytest.raises(ValueError, match="event bucket does not match"):
        read_evidence(store.client, "another-bucket", event)
