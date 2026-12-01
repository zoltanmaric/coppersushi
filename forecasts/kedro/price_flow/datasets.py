"""Polars table previews for the Kedro-Viz metadata panel."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from catboost import CatBoostRegressor
from forecasts.config import FEATURES
from forecasts.model.training import read_model_files, save_models
from kedro.io import AbstractDataset, DatasetError
from forecasts.inputs.sources import BASELINE_INPUTS, SmardArchive
from kedro_datasets._typing import TablePreview
from kedro_datasets.polars import EagerPolarsDataset


class PriceTable(EagerPolarsDataset):
    """Preserve null timestamps as JSON null when previewing a price revision."""

    def preview(self, nrows: int = 100) -> TablePreview:
        sample = self.load().head(nrows)
        headers = [f'{name} · {dtype}' for name, dtype in sample.schema.items()]
        return TablePreview({'index': list(range(sample.height)), 'columns': headers,
                             'data': [list(row) for row in sample.iter_rows()]})


class SmardArchiveDataset(AbstractDataset[SmardArchive, SmardArchive]):
    """Open the registered archive using the collector's verification boundary."""

    def __init__(self, filepath: str) -> None:
        self.filepath = Path(filepath)

    def load(self) -> SmardArchive:
        return SmardArchive.read(self.filepath, BASELINE_INPUTS["prices"]["sha256"])

    def save(self, data: SmardArchive) -> None:
        raise DatasetError("The registered SMARD archive is read-only")

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.filepath)}

    def preview(self) -> TablePreview:
        with ZipFile(BytesIO(self.load().payload)) as archive:
            members = sorted(archive.infolist(), key=lambda entry: entry.filename)
            return TablePreview({"index": list(range(len(members))), "columns": ["ZIP member", "Bytes"],
                                 "data": [[entry.filename, entry.file_size] for entry in members]})


class MonthlyModelsDataset(AbstractDataset[dict[str, CatBoostRegressor], dict[str, CatBoostRegressor]]):
    """Use the same model files as monthly training and daily inference."""

    def __init__(self, filepath: str) -> None:
        self.directory = Path(filepath)

    def load(self) -> dict[str, CatBoostRegressor]:
        return read_model_files(self.directory, FEATURES.keys())

    def save(self, data: dict[str, CatBoostRegressor]) -> None:
        save_models(self.directory, data)

    def _describe(self) -> dict[str, str]:
        return {"filepath": str(self.directory)}
