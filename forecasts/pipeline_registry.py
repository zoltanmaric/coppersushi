"""Register the public forecast workflows for Kedro and Kedro-Viz."""
from kedro.pipeline import Pipeline

from coppersushi.pipelines.market_data.data_sources.observatory import create_pipeline as prepare_observatory_edition
from forecasts.backtest.from_sources import create_pipeline as backtest_from_sources
from forecasts.backtest.pipeline import create_pipeline as backtest
from forecasts.evaluation.issued import create_pipeline as score_issued_forecast
from forecasts.evaluation.pipeline import create_pipeline as evaluate_model_versions
from forecasts.evaluation.trace import inspect_delivery_interval
from forecasts.inference.pipeline import create_pipeline as inference
from forecasts.pipeline_names import PipelineName
from forecasts.training.pipeline import create_pipeline as training


def register_pipelines() -> dict[str, Pipeline]:
    """Expose the forecast workflows with the standard backtest as the default."""
    standard_backtest = backtest()
    return {
        PipelineName.DEFAULT.value: standard_backtest,
        PipelineName.BACKTEST.value: standard_backtest,
        PipelineName.BACKTEST_FROM_SOURCES.value: backtest_from_sources(),
        PipelineName.TRAINING.value: training(),
        PipelineName.INFERENCE.value: inference(),
        PipelineName.EVALUATE_MODEL_VERSIONS.value: evaluate_model_versions(),
        PipelineName.PREPARE_OBSERVATORY_EDITION.value: prepare_observatory_edition(),
        PipelineName.SCORE_ISSUED_FORECAST.value: score_issued_forecast(),
        PipelineName.INSPECT_DELIVERY_INTERVAL.value: inspect_delivery_interval(),
    }
