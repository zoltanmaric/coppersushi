"""Polars table previews for the Kedro-Viz metadata panel."""
from kedro_datasets._typing import TablePreview
from kedro_datasets.polars import EagerPolarsDataset


class PriceTable(EagerPolarsDataset):
    """Preserve null timestamps as JSON null when previewing a price revision."""

    def preview(self, nrows: int = 2) -> TablePreview:
        sample = self.load().head(nrows)
        return TablePreview({'index': list(range(sample.height)), 'columns': sample.columns,
                             'data': [list(row) for row in sample.iter_rows()]})
