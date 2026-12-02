"""Register the public forecast workflows for Kedro and Kedro-Viz."""
from kedro.pipeline import Pipeline

from forecasts.inference.pipeline import create_pipeline as inference
from forecasts.evaluation.pipeline import create_pipeline as evaluate_model_versions
from forecasts.evaluation.trace import inspect_delivery_interval
from forecasts.pipeline_names import PipelineName
from forecasts.training.pipeline import create_pipeline as training


def register_pipelines() -> dict[str, Pipeline]:
    """Register daily workflows, saved-model evaluation and delivery-interval inspection."""
    train, issue = training(), inference()
    return {
        PipelineName.DEFAULT.value: train + issue,
        PipelineName.TRAINING.value: train,
        PipelineName.INFERENCE.value: issue,
        PipelineName.EVALUATE_MODEL_VERSIONS.value: evaluate_model_versions(),
        PipelineName.INSPECT_DELIVERY_INTERVAL.value: inspect_delivery_interval(),
    }
