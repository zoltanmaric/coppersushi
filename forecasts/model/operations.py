"""Execute forecast operations directly or bind the same nodes to a persistent catalog."""
from collections.abc import Callable
from inspect import getsource
from typing import get_args, get_origin, get_type_hints

from kedro.io import AbstractDataset, DataCatalog, MemoryDataset
from kedro.pipeline import Node, Pipeline
from kedro.pipeline.preview_contract import TextPreview
from kedro.runner import SequentialRunner
import pandera.polars as pa
from pandera.typing.polars import DataFrame


def execute(operation: Pipeline, **inputs: object) -> object:
    """Evaluate a single-output operation on the caller's in-memory values."""
    datasets: dict[str, AbstractDataset] = {name: MemoryDataset(copy_mode="assign") for name in operation.datasets()}
    datasets.update({name: MemoryDataset(data=value, copy_mode="assign") for name, value in inputs.items()})
    catalog = DataCatalog(datasets)
    result, = SequentialRunner().run(operation, catalog).values()
    return result.load()


def table_node(fn: Callable[..., DataFrame], inputs: str | list[str] | dict[str, str], output: str) -> Node:
    """Bind the preview to the actual return type of the registered callable."""
    annotation = get_type_hints(fn)["return"]
    models = (get_args(annotation) if get_origin(annotation) is DataFrame else
              tuple(get_args(member)[0] for member in get_args(annotation)))
    return Node(fn, inputs, output, preview_fn=schema_preview(*models))


def schema_preview(*models: type[pa.DataFrameModel]) -> Callable[[], TextPreview]:
    """Show the declared output schema, including fields inherited from project models."""
    def preview() -> TextPreview:
        declarations = []
        for cls in dict.fromkeys(cls for model in models for cls in model.__mro__):
            if cls is pa.DataFrameModel or not issubclass(cls, pa.DataFrameModel):
                continue
            declarations.append(getsource(cls).rstrip())
        return TextPreview(content='\n\n'.join(declarations))
    return preview
