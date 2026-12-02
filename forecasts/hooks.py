"""Retain selective training inputs and expose selected catalog statistics to Kedro-Viz."""
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from kedro.framework.context import KedroContext
from kedro.framework.hooks import hook_impl
from kedro.io import DataCatalog, DatasetError
from kedro.io.core import VersionNotFoundError
from kedro.pipeline import Pipeline
from polars.exceptions import PolarsError

from forecasts.backtest.stored_features import StoredFeatureTable
from forecasts.pipeline_names import PipelineName
from forecasts.run_directory import bind_run_config, bind_saved_model_evaluation
from forecasts.datasets import (BacktestFeatureTable, DeliveryFeatureTable, FitPartitionedTable, PriceTable, PublishedFitDataset,
                                               StandaloneForecastTable, StandaloneTrainingTable, VerifiedPriceSnapshot)


class RetainTrainingInputsHook:
    @hook_impl
    def before_pipeline_run(self, pipeline: Pipeline, catalog: DataCatalog) -> None:
        if "published_model_version" not in pipeline.all_outputs():
            return
        for name in pipeline.inputs() & set(catalog.filter(by_type=StandaloneTrainingTable)):
            table = catalog[name]
            if isinstance(table, StandaloneTrainingTable):
                table.retain_input()


class PinnedBacktestHook:
    @hook_impl
    def before_pipeline_run(self, run_params: dict, catalog: DataCatalog, pipeline: Pipeline) -> None:
        """Check the selected output even when a partial run skips the config's consumers."""
        selected = run_params["pipeline_names"] or [PipelineName.DEFAULT]
        if PipelineName.EVALUATE_MODEL_VERSIONS in selected:
            bind_saved_model_evaluation(catalog.load("params:backtest_output"), catalog.load("params:restore_models"),
                                        catalog.load("forecast_run_config"))
        elif {PipelineName.DEFAULT, PipelineName.BACKTEST}.intersection(selected):
            bind_run_config(catalog.load("params:backtest_output"), catalog.load("forecast_run_config"))

        outputs = pipeline.all_outputs()
        inputs = pipeline.inputs()
        fit_outputs = {"train_model_versions.price_models", "train_model_versions.seasonal_references", "published_model_versions"}
        partitions = inputs & set(catalog.filter(by_type=FitPartitionedTable))
        if partitions and outputs & fit_outputs:
            raise ValueError(f"Recompute training partitions from the verified prices and features before fitting: {sorted(partitions)}")
        for name in outputs & set(catalog.filter(by_type=BacktestFeatureTable)):
            table = catalog[name]
            assert isinstance(table, BacktestFeatureTable)
            # A partial run fed by retained feature intermediates must check its result against the source.
            table.expect_pipeline_features = not any(source.startswith("backtest.") for source in inputs)



class ReplayStatsHook:
    @hook_impl
    def after_context_created(self, context: KedroContext) -> None:
        self.stats_path = context.project_path / ".viz" / "stats.json"

    @hook_impl
    def after_catalog_created(self, catalog: DataCatalog) -> None:
        """Viz reads stats.json immediately after creating the catalog with --include-hooks."""
        self._refresh(catalog)

    @hook_impl(trylast=True)
    def after_pipeline_run(self, catalog: DataCatalog) -> None:
        self._refresh(catalog)

    def _refresh(self, catalog: DataCatalog) -> None:
        table_types = (PriceTable, BacktestFeatureTable, StoredFeatureTable, FitPartitionedTable, VerifiedPriceSnapshot, DeliveryFeatureTable, StandaloneTrainingTable, StandaloneForecastTable)
        stats: dict[str, dict[str, int]] = {}
        for name in sorted(catalog.filter(by_type=[*table_types, PublishedFitDataset])):
            dataset = catalog[name]
            try:
                if isinstance(dataset, table_types) and dataset.exists():
                    if measured := dataset.parquet_stats():
                        stats[name] = measured
                elif isinstance(dataset, PublishedFitDataset):
                    stats[name] = dataset.bundle_stats()
            except (VersionNotFoundError, FileNotFoundError):
                continue
            except (OSError, ValueError, DatasetError, PolarsError) as error:
                logging.getLogger(__name__).warning("Statistics unavailable for %s (%s): %s", name, dataset, error)

        self.stats_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.stats_path.parent) as tmp:
            staged = Path(tmp) / "stats.json"
            staged.write_text(json.dumps(stats))
            staged.replace(self.stats_path)
