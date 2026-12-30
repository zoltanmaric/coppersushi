"""Contract checks against synthetic EPEX HTML and Drupal responses."""
from datetime import UTC, date, datetime
from pathlib import Path
from typing import get_args
from urllib.parse import parse_qs, urlsplit

import pytest

from coppersushi.pipelines.market_data.data_sources.epex_auction_curves import (
    discovery_request, parse_window, read_prior_revisions, request,
)
from coppersushi.pipelines.market_data.epex_curves import (
    CurveRequest, NoCurvesPublished, curve_revision, decode_curves,
)
from coppersushi.pipelines.market_data.epex_replay import Requests, frame
from coppersushi.pipelines.market_data.response_models import EpexZone
from coppersushi.pipelines.market_day import MarketDay

FIXTURES = Path(__file__).parent / "fixtures"
DAY = date(2026, 12, 16)
POLL = CurveRequest(zone="DE-LU", delivery_date=DAY)


def test_discovery_uses_the_undated_page_and_berlin_calendar_dates() -> None:
    discovery = discovery_request()
    assert discovery.get_method() == "GET"
    assert "delivery_date" not in parse_qs(urlsplit(discovery.full_url).query)
    dates = parse_window((FIXTURES / "epex_spring_window.html").read_bytes())
    assert dates.date_window == (date(2026, 3, 28), date(2026, 3, 29), date(2026, 3, 30))
    assert set(dates.zones) == set(get_args(EpexZone))


def test_discovery_and_curve_post_use_the_successful_capture_user_agent() -> None:
    for req in (discovery_request(), request("DE-LU", MarketDay.on(DAY))):
        assert req.get_header("User-agent") == (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
        )
        assert not req.has_header("Cookie")


def test_missing_zone_fails_discovery() -> None:
    with pytest.raises(ValueError, match="missing .*NO5"):
        parse_window((FIXTURES / "epex_missing_zone.html").read_bytes())


def test_post_has_matching_date_and_product_in_query_and_form() -> None:
    window = parse_window((FIXTURES / "epex_window.html").read_bytes())
    poll = request("NO5", MarketDay.on(window.date_window[-1]))
    assert poll.get_method() == "POST"
    query = parse_qs(urlsplit(poll.full_url).query)
    assert query["delivery_date"] == ["2026-12-16"]
    assert query["market_area"] == ["NO5"]
    assert query["product"] == ["15"]
    assert query["data_mode"] == ["aggregated"]
    assert isinstance(poll.data, bytes)
    assert parse_qs(poll.data.decode())["filters[delivery_date]"] == ["16 Dec. 2026"]


@pytest.mark.parametrize(("fixture", "error", "reason"), [
    ("epex_empty.json", NoCurvesPublished, "No aggregated curves"),
    ("epex_missing_side.json", ValueError, "unexpected curve sides"),
    ("epex_window.html", ValueError, "Expecting value"),
])
def test_unusable_curves(fixture: str, error: type[ValueError], reason: str) -> None:
    with pytest.raises(error, match=reason):
        decode_curves((FIXTURES / fixture).read_bytes(), POLL)


def test_zone_and_date_are_bound_to_the_request() -> None:
    body = (FIXTURES / "epex_day.json").read_bytes()
    with pytest.raises(ValueError, match="market_area"):
        decode_curves(body, CurveRequest(zone="AT", delivery_date=DAY))
    with pytest.raises(ValueError, match="delivery_dates"):
        decode_curves(body, CurveRequest(zone="DE-LU", delivery_date=date(2026, 12, 15)))


def test_repeated_volumes_and_unequal_sides_are_preserved() -> None:
    tables = decode_curves((FIXTURES / "epex_day.json").read_bytes(), POLL)
    points = tables["curve_points"]
    assert points.height == 96 * 3
    assert points["side"].to_list()[:3] == ["demand", "supply", "demand"]
    assert points["volume_mwh"].to_list()[:3] == [12, 12, 12]
    assert points["source_order"].to_list()[:3] == [0, 0, 1]
    assert tables["curve_captures"].item(0, "source_updated_at") == datetime(2026, 12, 15, 12, 20, tzinfo=UTC)
    vertices = points.sort(["side", "interval", "source_order"]).drop("revision_sha256").rows()
    assert curve_revision(POLL, vertices) == points.item(0, "revision_sha256")
    vertices[0] = (*vertices[0][:-1], vertices[0][-1] + 1)
    assert curve_revision(POLL, vertices) != points.item(0, "revision_sha256")


def test_dst_delivery_days() -> None:
    spring = CurveRequest(zone="DE-LU", delivery_date=date(2026, 3, 29))
    points = decode_curves((FIXTURES / "epex_spring.json").read_bytes(), spring)["curve_points"]
    assert points["interval"].n_unique() == 92
    autumn = CurveRequest(zone="DE-LU", delivery_date=date(2026, 10, 25))
    with pytest.raises(ValueError, match="repeated-hour"):
        decode_curves((FIXTURES / "epex_autumn.json").read_bytes(), autumn)


def test_prior_empty_response_has_no_revision(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("EPEX_PREVIOUS", str(FIXTURES / "epex_prior.json"))
    with caplog.at_level("INFO"):
        previous = read_prior_revisions(frame(Requests, [(DAY, POLL.zone)]))
    assert previous.is_empty()
    assert "2026-12-16 DE-LU" in caplog.text
    assert "No aggregated curves published" in caplog.text
