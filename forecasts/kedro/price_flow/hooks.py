"""Supply stock Kedro-Viz with statistics for the currently selected catalog."""
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from kedro.framework.context import KedroContext
from kedro.framework.hooks import hook_impl
from kedro.io import DataCatalog, DatasetError
from kedro.io.core import VersionNotFoundError
from polars.exceptions import PolarsError

from forecasts.kedro.price_flow.datasets import (FitPartitionedTable, PriceTable, PublishedFitDataset,
                                               SnapshotBoundTable, StandaloneForecastTable, StandaloneTrainingTable, VerifiedPriceSnapshot)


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
        table_types = (PriceTable, FitPartitionedTable, VerifiedPriceSnapshot, SnapshotBoundTable, StandaloneTrainingTable, StandaloneForecastTable)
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
