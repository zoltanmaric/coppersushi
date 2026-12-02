"""One Kedro configuration and catalog for the forecast command-line entry points."""
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from kedro.config import OmegaConfigLoader
from kedro.io import DataCatalog
from omegaconf.resolvers import oc

PROJECT = Path(__file__).resolve().parent
_CATALOG_PATHS = ("config_path", "snapshot_path", "backtest_output", "restore_models", "snapshot_declaration")
_CATALOG_PARAMETERS = {*_CATALOG_PATHS, "delivery_date", "require_complete"}


def forecast_path(relative: str) -> str:
    return str((PROJECT / relative).resolve())


class ReplayConfigLoader(OmegaConfigLoader):
    """Bind the catalog and nodes to the effective parameters after YAML and CLI overrides."""

    def __getitem__(self, key: str) -> dict[str, Any]:
        if key == "catalog":
            # Kedro resolves each configuration family independently. Bind catalog
            # locations to the same merged values that the nodes receive.
            parameters = self["parameters"]
            catalog_bindings = {
                name: value.isoformat() if isinstance(value, date) else str(value) if isinstance(value, Path) else value
                for name, value in parameters.items()
                if name in _CATALOG_PARAMETERS
            }
            model_directory = parameters["restore_models"]
            if model_directory is not None and model_directory.name != "models":
                raise ValueError("restore_models must point to a saved run's models directory")
            catalog_bindings["stored_run"] = str(model_directory.parent if model_directory else parameters["backtest_output"])
            self["globals"] = {**self["globals"], "catalog_bindings": catalog_bindings}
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
            for name in _CATALOG_PATHS:
                if values[name] is not None or name != "restore_models":
                    values[name] = Path(values[name]).resolve()
            configured_snapshot = values["snapshot_path"]
            default_snapshot = Path(self["globals"]["snapshot_path"]).resolve()
            explicit_destination = "snapshot_path" in self.runtime_params or configured_snapshot != default_snapshot
            values["snapshot_destination"] = configured_snapshot if explicit_destination else None
            if values["issue_time"] is not None:
                raise ValueError("The snapshot CLI requires a historical issue cutoff")
            if type(values["require_complete"]) is not bool:
                raise ValueError("require_complete must be a boolean")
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
