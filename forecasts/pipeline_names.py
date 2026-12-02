"""Public names accepted by Kedro and its command line."""
from enum import StrEnum


class PipelineName(StrEnum):
    DEFAULT = "__default__"
    BACKTEST = "backtest"
    TRAINING = "training"
    INFERENCE = "inference"
    EVALUATE_MODEL_VERSIONS = "evaluate_model_versions"
    INSPECT_DELIVERY_INTERVAL = "inspect_delivery_interval"
