"""Retrieve saved evidence for a forecast delivery interval."""
from kedro.pipeline import Pipeline

from forecasts.evaluation.trace import inspect_delivery_interval


def create_pipeline() -> Pipeline:
    """Inspect the inputs, model version, forecast and price actual for one delivery interval."""
    return inspect_delivery_interval()
