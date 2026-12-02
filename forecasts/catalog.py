"""One Kedro configuration and catalog for the forecast command-line entry points."""
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from kedro.config import OmegaConfigLoader
from kedro.io import DataCatalog
from omegaconf.resolvers import oc

PROJECT = Path(__file__).resolve().parent / "kedro"


def forecast_path(relative: str) -> str:
    return str((PROJECT.parent / relative).resolve())


class ReplayConfigLoader(OmegaConfigLoader):
    """Bind the catalog and nodes to the effective parameters after YAML and CLI overrides."""

    def __getitem__(self, key: str) -> dict[str, Any]:
        values = super().__getitem__(key)
        if key == "parameters":
            raw = values["delivery_date"]
            if isinstance(raw, str):
                values["delivery_date"] = date.fromisoformat(raw)
            elif type(raw) is not date:
                raise ValueError("delivery_date must be an ISO calendar date")
            quarter = values["delivery_utc"]
            instant = datetime.fromisoformat(quarter) if isinstance(quarter, str) else quarter
            if not isinstance(instant, datetime) or instant.utcoffset() is None:
                raise ValueError("delivery_utc requires a timestamp with a UTC offset")
            values["delivery_utc"] = instant.astimezone(UTC)
            for name in ("backtest_output", "snapshot_path"):
                values[name] = Path(values[name]).resolve()
            values["snapshot_destination"] = values["snapshot_path"] if "snapshot_path" in self.runtime_params else None
            if type(values["require_complete"]) is not bool:
                raise ValueError("require_complete must be a boolean")
        if key == "catalog":
            coverage = self["parameters"]["require_complete"]
            for entry in values.values():
                if entry.get("require_complete") == "params:require_complete":
                    entry["require_complete"] = coverage
        return values


CONFIG_LOADER_ARGS: dict[str, Any] = {
    'base_env': 'base',
    'default_run_env': 'base',
    'custom_resolvers': {'oc.env': oc.env, 'forecast_path': forecast_path},
}


def forecast_catalog(parameters: dict[str, Any]) -> DataCatalog:
    """Resolve the same catalog files and runtime overrides as stock kedro run."""
    loader = ReplayConfigLoader(str(PROJECT / "conf"), runtime_params=parameters, **CONFIG_LOADER_ARGS)
    return DataCatalog.from_config(loader["catalog"])
