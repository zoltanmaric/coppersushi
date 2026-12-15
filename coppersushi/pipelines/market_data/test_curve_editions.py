"""EPEX publication, replay and isolation in the shared market archive."""
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest
from mypy_boto3_s3 import S3Client
from pydantic import ValidationError

from coppersushi.pipelines.market_data.data_sources.editions import publish_edition, read_edition, read_editions
from coppersushi.pipelines.market_data.data_sources.market_incident_evidence import read_evidence
from coppersushi.pipelines.market_data.data_sources.prices import resolve_day
from coppersushi.pipelines.market_data.data_sources.responses import save_diagnostic, save_response
from coppersushi.pipelines.market_data.epex_curves import CurvePoints, CurveRequest, SilverCurves, decode_curves
from coppersushi.pipelines.market_data.market_replay import publisher_products
from coppersushi.pipelines.market_data.resolution import CNEC_POLICY, PriceUnavailable
from coppersushi.pipelines.market_data.response_models import AttemptOutcome, Poll, ResponseReceipt
from coppersushi.pipelines.market_data.test_editions import ArchiveS3, T
from coppersushi.pipelines.market_data.test_market_incident_evidence import event_fixture

BUCKET = "test-bucket"
REQUEST = CurveRequest(zone="DE-LU", delivery_date=date(2026, 12, 16))


def _capture(client: S3Client, *, suffix: bytes = b"") -> tuple[ResponseReceipt, SilverCurves]:
    body = (Path(__file__).parent / "fixtures" / "epex_day.json").read_bytes() + suffix
    poll = Poll(attempt_id=uuid4(), publisher="epex", dataset="day_ahead_auction_curves",
                zone="DE-LU", delivery_day=REQUEST.delivery_date)
    receipt = save_response(client, BUCKET, poll, body, received_at=T, http_status=200)
    return receipt, decode_curves(body, REQUEST)


def test_same_vertices_commit_once_and_each_receipt_can_recover_an_incident(s3_client: S3Client) -> None:
    receipts = [_capture(s3_client), _capture(s3_client, suffix=b"\n")]
    assert receipts[0][0].body_sha256 != receipts[1][0].body_sha256
    for receipt, curves in receipts:
        publish_edition(s3_client, BUCKET, receipt, curves)
        publish_edition(s3_client, BUCKET, receipt, curves)
        key = f"market-data/editions/v1/{REQUEST.delivery_date}/{receipt.attempt_id}.parquet"
        etag = s3_client.head_object(Bucket=BUCKET, Key=key)["ETag"].strip('"')
        edition, rows = read_edition(s3_client, BUCKET, key, etag=etag)
        assert edition.receipt == receipt
        assert isinstance(rows, dict)
        assert rows["curve_points"].equals(curves["curve_points"])
        assert rows["curve_captures"].equals(curves["curve_captures"])
        event = event_fixture("edition_created_event.json")
        event["detail"]["bucket"]["name"] = BUCKET
        event["detail"]["object"].update(key=key, etag=etag)
        recovery, = read_evidence(s3_client, BUCKET, event)
        assert (recovery.publisher, recovery.zone, recovery.kind) == ("epex", REQUEST.zone, "complete")
        assert recovery.evidence_id == str(receipt.attempt_id)
    assert s3_client.list_objects_v2(Bucket=BUCKET, Prefix="market-data/curve-points/")["KeyCount"] == 1
    assert s3_client.list_objects_v2(Bucket=BUCKET, Prefix="market-data/editions/")["KeyCount"] == 2


def test_point_write_interruption_keeps_price_audits_isolated() -> None:
    store = ArchiveS3()
    receipt, curves = _capture(store.client)
    store.lose_ack = "/curve-points/"
    with pytest.raises(TimeoutError):
        publish_edition(store.client, BUCKET, receipt, curves)
    assert not any("/editions/" in key for key in store.objects)
    publish_edition(store.client, BUCKET, receipt, curves)
    points_key, = [key for key in store.objects if "/curve-points/" in key]
    store.objects[points_key] = b"corrupt"
    edition_key, = [key for key in store.objects if "/editions/" in key]
    store.objects[edition_key] = b"corrupt"
    assert read_editions(store.client, BUCKET, REQUEST.delivery_date, T + timedelta(minutes=1)) == []
    with pytest.raises(ValueError, match="Invalid curve points"):
        publish_edition(store.client, BUCKET, receipt, curves)


def test_unsupported_products_and_zones_cannot_cross_the_poll_boundary() -> None:
    assert dict(publisher_products().iter_rows())["epex"] == "day_ahead_auction_curves"
    for publisher, dataset, zone in [
        ("smard", "day_ahead_auction_curves", "DE-LU"), ("epex", "day_ahead_auction_prices", "DE-LU"),
        ("entsoe", "day_ahead_auction_prices", "NO1"), ("epex", "day_ahead_auction_curves", "HR"),
    ]:
        with pytest.raises(ValidationError):
            Poll.model_validate(dict(attempt_id=uuid4(), publisher=publisher, dataset=dataset,
                                     zone=zone, delivery_day=REQUEST.delivery_date))


def test_price_gaps_exclude_curve_diagnostics() -> None:
    store = ArchiveS3()
    failure = AttemptOutcome(attempt_id=uuid4(), publisher="epex", dataset="day_ahead_auction_curves",
                             zone="DE-LU", delivery_day=REQUEST.delivery_date, completed_at=T,
                             outcome="failed", rows=0, diagnostic="Missing curves")
    save_diagnostic(store.client, BUCKET, failure)
    results = resolve_day(store.client, BUCKET, REQUEST.delivery_date, ("DE-LU",),
                          datetime(2026, 12, 15, 14, tzinfo=UTC), CNEC_POLICY)
    assert len(results) == 96
    assert all(isinstance(row, PriceUnavailable) and not row.attempt_ids for row in results)


def test_invalid_capture_or_vertices_never_publish() -> None:
    store = ArchiveS3()
    receipt, curves = _capture(store.client)
    with pytest.raises(ValueError, match="does not match receipt"):
        publish_edition(store.client, BUCKET, receipt.model_copy(update={"zone": "NL"}), curves)

    points = curves["curve_points"]
    curves["curve_points"] = CurvePoints.validate(points.filter(pl.col("side") == "supply"))
    with pytest.raises(ValueError, match="Incomplete curves"):
        publish_edition(store.client, BUCKET, receipt, curves)

    curves["curve_points"] = CurvePoints.validate(points.with_columns(
        pl.col("price_eur_mwh").shift(1, fill_value=0)
    ))
    with pytest.raises(ValueError, match="coordinates disagree"):
        publish_edition(store.client, BUCKET, receipt, curves)
    assert len(store.objects) == 1
