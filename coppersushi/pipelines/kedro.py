"""Run a registered operation against in-memory inputs supplied by its caller."""
from kedro.io import AbstractDataset, DataCatalog, MemoryDataset
from kedro.pipeline import Pipeline
from kedro.runner import SequentialRunner


def execute(operation: Pipeline, **inputs: object) -> object:
    """Evaluate a single-output operation on the caller's in-memory values."""
    datasets: dict[str, AbstractDataset] = {name: MemoryDataset(copy_mode="assign") for name in operation.datasets()}
    datasets.update({name: MemoryDataset(data=value, copy_mode="assign") for name, value in inputs.items()})
    catalog = DataCatalog(datasets)
    result, = SequentialRunner().run(operation, catalog).values()
    return result.load()
