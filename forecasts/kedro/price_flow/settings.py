"""The replay uses a single configuration with an explicit input path."""
from datetime import UTC, date, datetime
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
            quarter = values["delivery_utc"]
            instant = datetime.fromisoformat(quarter) if isinstance(quarter, str) else quarter
            if not isinstance(instant, datetime) or instant.utcoffset() is None:
                raise ValueError("delivery_utc requires a timestamp with a UTC offset")
            values["delivery_utc"] = instant.astimezone(UTC)
            for name in ("backtest_output", "snapshot_path"):
                values[name] = Path(values[name]).resolve()
            restore = values.get("restore_models")
            values["fit_storage"] = {"output": values["backtest_output"],
                                     "restore_models": Path(restore).resolve() if restore else None}
        return values


CONFIG_LOADER_CLASS = ReplayConfigLoader
HOOKS = (ReplayStatsHook(),)

CONFIG_LOADER_ARGS = {
    'base_env': 'base',
    'default_run_env': 'base',
    'custom_resolvers': {'oc.env': oc.env, 'forecast_path': forecast_path},
}
