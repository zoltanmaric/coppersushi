"""Supply stock Kedro-Viz with statistics for the replay's saved artifacts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kedro.framework.hooks import hook_impl
from kedro.io import DataCatalog
from kedro.pipeline import Pipeline

from forecasts.kedro.price_flow.datasets import FitPartitionedTable, PriceTable, PublishedFitDataset, VerifiedPriceSnapshot


class ReplayStatsHook:
    @hook_impl(trylast=True)
    def after_pipeline_run(self, run_params: dict[str, Any], catalog: DataCatalog, pipeline: Pipeline) -> None:
        project = Path(run_params["project_path"])
        stats_file = project / ".viz" / "stats.json"
        # Viz writes its own dataset statistics first.
        stats = json.loads(stats_file.read_text()) if stats_file.exists() else {}
        # Inspect the current catalog so a quarter-only run retains the full backtest statistics.
        table_types = (PriceTable, FitPartitionedTable, VerifiedPriceSnapshot)
        for name in sorted(catalog.filter(by_type=list(table_types))):
            dataset = catalog.get(name)
            if isinstance(dataset, table_types) and dataset.exists():
                stats[name] = dataset.parquet_stats()

        for name in sorted(pipeline.datasets() & set(catalog.filter(by_type=PublishedFitDataset))):
            fit = catalog.get(name)
            if isinstance(fit, PublishedFitDataset):
                stats[name] = fit.bundle_stats()

        stats_file.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=stats_file.parent) as tmp:
            staged = Path(tmp) / "stats.json"
            staged.write_text(json.dumps(stats))
            staged.replace(stats_file)
