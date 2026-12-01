"""Polars table previews for the Kedro-Viz metadata panel."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from kedro.io import AbstractDataset, DatasetError
from forecasts.inputs.sources import BASELINE_INPUTS
from kedro_datasets._typing import TablePreview
from kedro_datasets.polars import EagerPolarsDataset


class PriceTable(EagerPolarsDataset):
    """Preserve null timestamps as JSON null when previewing a price revision."""

    def preview(self, nrows: int = 100) -> TablePreview:
        sample = self.load().head(nrows)
        headers = [f'{name} · {dtype}' for name, dtype in sample.schema.items()]
        return TablePreview({'index': list(range(sample.height)), 'columns': headers,
                             'data': [list(row) for row in sample.iter_rows()]})


class SmardArchive(AbstractDataset[bytes, bytes]):
    """Read and verify the registered historical price archive."""

    def __init__(self, filepath: str):
        self.filepath = Path(filepath)

    def load(self) -> bytes:
        payload = self.filepath.read_bytes()
        if sha256(payload).hexdigest() != BASELINE_INPUTS['prices']['sha256']:
            raise DatasetError(f'SMARD archive checksum mismatch: {self.filepath}')
        return payload

    def save(self, data: bytes) -> None:
        raise DatasetError('The registered SMARD archive is read-only')

    def _describe(self) -> dict[str, str]:
        return {'filepath': str(self.filepath)}

    def preview(self) -> TablePreview:
        with ZipFile(BytesIO(self.load())) as archive:
            members = sorted(archive.infolist(), key=lambda entry: entry.filename)
            return TablePreview({'index': list(range(len(members))), 'columns': ['ZIP member', 'Bytes'],
                                 'data': [[entry.filename, entry.file_size] for entry in members]})
