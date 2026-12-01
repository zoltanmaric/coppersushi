"""Supply stock Kedro-Viz with statistics for the replay's saved artifacts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kedro.framework.hooks import hook_impl
from kedro.io import DataCatalog
from kedro.pipeline import Pipeline

from .datasets import PublishedFitDataset, PriceTable


class ReplayStatsHook:
    @hook_impl
    def after_catalog_created(self, catalog: DataCatalog, load_versions: dict[str, str] | None) -> None:
        if load_versions and "monthly_fit" in load_versions:
            if "published_fit" in load_versions and load_versions["published_fit"] != load_versions["monthly_fit"]:
                raise ValueError("Conflicting version pins for published_fit and its monthly_fit alias")
            catalog["published_fit"] = catalog["monthly_fit"]

    @hook_impl(trylast=True)
    def after_pipeline_run(self, run_params: dict[str, Any], catalog: DataCatalog, pipeline: Pipeline) -> None:
        project = Path(run_params["project_path"])
        stats_file = project / ".viz" / "stats.json"
        # Viz writes its own dataset statistics first.
        stats = json.loads(stats_file.read_text()) if stats_file.exists() else {}
        for name in sorted(pipeline.datasets() & set(catalog.filter(by_type=PriceTable))):
            dataset = catalog.get(name)
            if isinstance(dataset, PriceTable):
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
