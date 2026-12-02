"""Public names accepted by Kedro and its command line."""
from enum import StrEnum


class PipelineName(StrEnum):
    DEFAULT = "__default__"
    TRAINING = "training"
    INFERENCE = "inference"
