"""Register the public forecast workflows for Kedro and Kedro-Viz."""
from kedro.pipeline import Pipeline

from forecasts.inference.pipeline import create_pipeline as inference
from forecasts.pipeline_names import PipelineName
from forecasts.training.pipeline import create_pipeline as training


def register_pipelines() -> dict[str, Pipeline]:
    """Train and issue a delivery day together or run either workflow individually."""
    train, issue = training(), inference()
    return {
        PipelineName.DEFAULT.value: train + issue,
        PipelineName.TRAINING.value: train,
        PipelineName.INFERENCE.value: issue,
    }
