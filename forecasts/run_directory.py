"""Bind a forecast run directory to one snapshot and configuration."""
from collections.abc import Iterator
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from forecasts.config import RunConfig
from forecasts.inputs.snapshot import canonical


@contextmanager
def lock_run_directory(output: Path, mode: int) -> Iterator[None]:
    fd = os.open(output, os.O_RDONLY)
    try:
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


def bind_run_config(output: Path, config: RunConfig) -> None:
    """Claim an empty evaluation directory or verify its previously recorded settings."""
    output.mkdir(parents=True, exist_ok=True)
    with lock_run_directory(output, fcntl.LOCK_EX):
        recorded = output / "config.json"
        if recorded.exists():
            if RunConfig.from_dict(json.loads(recorded.read_bytes())) != config:
                raise ValueError(f"Different run settings or snapshot already bound to {output}")
            return
        if any(output.iterdir()):
            raise ValueError(f"Cannot establish the producing settings of existing files in {output}; use a fresh directory")
        with TemporaryDirectory(dir=output) as temp:
            staged = Path(temp) / "config.json"
            staged.write_bytes(canonical(config.to_dict()))
            staged.replace(recorded)


def bind_saved_model_evaluation(output: Path, restore_models: Path | None, config: RunConfig) -> None:
    """Bind the evaluation output while keeping its source backtest intact."""
    if restore_models is None:
        raise ValueError("Evaluating saved versions requires the source run's models directory")
    if output.resolve() == restore_models.resolve().parent:
        raise ValueError("Evaluate saved versions in a separate output directory from the source run")
    bind_run_config(output, config)
