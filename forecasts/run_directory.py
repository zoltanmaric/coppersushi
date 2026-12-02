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
from forecasts.provenance import digest


@contextmanager
def lock_run_directory(output: Path, mode: int) -> Iterator[None]:
    fd = os.open(output, os.O_RDONLY)
    try:
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


def bind_run_config(output: Path, config: RunConfig) -> None:
    """Claim a producer's output and protect completed tracked runs and replay outputs."""
    _bind_output(output, config, models=None)


def bind_saved_model_evaluation(output: Path, restore_models: Path | None, config: RunConfig) -> None:
    """Bind the evaluation output to the producing model manifest before writing results."""
    if restore_models is None or restore_models.name != "models":
        raise ValueError("Evaluating saved versions requires the source run's models directory")
    models = restore_models.resolve()
    target = output.resolve()
    if target.is_relative_to(models.parent) or models.parent.is_relative_to(target):
        raise ValueError("Evaluate saved versions in a separate output directory from the source run")
    _bind_output(target, config, models=models)


def _bind_output(output: Path, config: RunConfig, *, models: Path | None) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with lock_run_directory(output, fcntl.LOCK_EX):
        recorded = output / "config.json"
        receipt = output / "evaluation_source.json"
        tracked = output / "manifest.json"
        if tracked.exists() and "artifacts" in json.loads(tracked.read_bytes()):
            raise ValueError(f"Completed tracked run at {output}; use a fresh output directory")
        if recorded.exists() and RunConfig.from_dict(json.loads(recorded.read_bytes())) != config:
            raise ValueError(f"Different run settings or snapshot already bound to {output}")
        if models is None:
            if receipt.exists():
                raise ValueError(f"{output} belongs to a saved-model evaluation; use a fresh output directory")
        else:
            if (output / "models").exists() or (output / "fit_diagnostics.json").exists() or tracked.exists():
                raise ValueError(f"{output} belongs to a producing backtest; use a separate output directory")
            if not receipt.exists() and any(output.iterdir()):
                raise ValueError(f"Cannot establish the source of existing files in {output}; use a fresh evaluation directory")
            if not models.is_dir():
                raise ValueError(f"Missing source models directory at {models}")
            source = models.parent
            model_manifest = source / "fit_diagnostics.json"
            if not model_manifest.exists():
                model_manifest = source / "manifest.json"
            identity = {"config_sha256": digest(source / "config.json"), "model_manifest_sha256": digest(model_manifest)}
            provenance = source / "manifest.json"
            if provenance.exists() and provenance != model_manifest:
                identity["tracked_manifest_sha256"] = digest(provenance)
            evidence = canonical(identity)
            if receipt.exists() and receipt.read_bytes() != evidence:
                raise ValueError(f"Different model source already bound to {output}; use a fresh evaluation directory")
            if not receipt.exists():
                _write_binding(receipt, evidence)
        if not recorded.exists():
            if any(path != receipt for path in output.iterdir()):
                raise ValueError(f"Cannot establish the producing settings of existing files in {output}; use a fresh directory")
            _write_binding(recorded, canonical(config.to_dict()))


def _write_binding(path: Path, payload: bytes) -> None:
    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        staged.write_bytes(payload)
        staged.replace(path)
