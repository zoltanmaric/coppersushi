"""The replay uses a single configuration with an explicit input path."""
from datetime import date
from pathlib import Path
from typing import Any

from kedro.config import OmegaConfigLoader

from omegaconf.resolvers import oc

from .hooks import ReplayStatsHook


def forecast_path(relative: str) -> str:
    return str(Path(__file__).resolve().parents[2] / relative)


class ReplayConfigLoader(OmegaConfigLoader):
    """Decode the delivery date after Kedro merges YAML and CLI parameters."""

    def __getitem__(self, key: str) -> dict[str, Any]:
        values = super().__getitem__(key)
        if key == "parameters":
            raw = values["delivery_date"]
            if isinstance(raw, str):
                values["delivery_date"] = date.fromisoformat(raw)
            elif type(raw) is not date:
                raise ValueError("delivery_date must be an ISO calendar date")
        return values


CONFIG_LOADER_CLASS = ReplayConfigLoader
HOOKS = (ReplayStatsHook(),)

CONFIG_LOADER_ARGS = {
    'base_env': 'base',
    'default_run_env': 'base',
    'custom_resolvers': {'oc.env': oc.env, 'forecast_path': forecast_path},
}
