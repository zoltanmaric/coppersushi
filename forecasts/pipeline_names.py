"""Public names accepted by Kedro and its command line."""
from enum import StrEnum


class PipelineName(StrEnum):
    DEFAULT = "__default__"
    BACKTEST = "backtest"
    BACKTEST_FROM_SOURCES = "backtest_from_sources"
    TRAINING = "training"
    INFERENCE = "inference"
    EVALUATE_MODEL_VERSIONS = "evaluate_model_versions"
    INSPECT_DELIVERY_INTERVAL = "inspect_delivery_interval"
    SCORE_ISSUED_FORECAST = "score_issued_forecast"
    PREPARE_OBSERVATORY_EDITION = "prepare_observatory_edition"
