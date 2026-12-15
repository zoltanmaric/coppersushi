"""Kedro entry point for replaying a daily EPEX collection."""
from kedro.pipeline import Node, Pipeline

from coppersushi.pipelines.market_data.data_sources.epex_auction_curves import (
    decode_attempts, discover_window, read_prior_revisions, replay_bronze,
)
from coppersushi.pipelines.market_data.epex_replay import (
    compare_revisions, initial_polls, publish_points, resolve_attempts, retry_incomplete,
)
from coppersushi.pipelines.market_data.market_replay import curve_route, index_market_editions, publisher_products


def validate_publisher_attempts() -> Pipeline:
    return Pipeline([
        Node(initial_polls, "bronze_receipts", "first_attempts", name="select_first_attempts"),
        Node(decode_attempts, "first_attempts", {"results": "initial_results", "points": "initial_points"},
             name="decode_and_validate_curves"),
        Node(retry_incomplete, ["bronze_receipts", "initial_results"], "retry_attempts",
             name="replay_incomplete_markets"),
        Node(decode_attempts, "retry_attempts", {"results": "retry_results", "points": "retry_points"},
             name="validate_retries"),
        Node(resolve_attempts, ["requested_markets", "initial_results", "retry_results"],
             {"selected": "complete_markets", "gaps": "unresolved_gaps"}, name="resolve_attempts"),
    ], namespace="validate_publisher_attempts", inputs=["requested_markets", "bronze_receipts"],
        outputs=["complete_markets", "unresolved_gaps", "initial_points", "retry_points"])


def create_pipeline() -> Pipeline:
    return Pipeline([
        Node(publisher_products, None, "publisher_products", name="list_market_publishers"),
        Node(curve_route, "publisher_products", "publisher_feed", name="select_archived_feed"),
        Node(discover_window, "publisher_feed", "requested_markets", name="apply_epex_window_policy"),
        Node(replay_bronze, "requested_markets", "bronze_receipts", name="replay_publisher_collection"),
        validate_publisher_attempts(),
        Node(read_prior_revisions, "requested_markets", "prior_revisions", name="load_previous_curves"),
        Node(compare_revisions, ["complete_markets", "prior_revisions"], "curve_captures",
             name="identify_revisions"),
        Node(publish_points, ["initial_points", "retry_points", "curve_captures"], "curve_points",
             name="publish_silver_points"),
        Node(index_market_editions, ["publisher_feed", "curve_captures", "curve_points"],
             "market_editions", name="index_market_editions"),
    ])


def register_pipelines() -> dict[str, Pipeline]:
    replay = create_pipeline()
    return {"__default__": replay, "replay_market_editions": replay}
