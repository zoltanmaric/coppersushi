"""Retrieve saved evidence for a forecast delivery quarter."""
from kedro.pipeline import Pipeline

from forecasts.evaluation.trace import quarter_inspection_pipeline


def create_pipeline() -> Pipeline:
    """Inspect the inputs, serving fit, prediction and score for one quarter."""
    return quarter_inspection_pipeline()
