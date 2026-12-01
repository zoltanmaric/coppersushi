"""The replay uses a single configuration with an explicit input path."""
from pathlib import Path

from omegaconf.resolvers import oc

from .hooks import ParquetStatsHook


def forecast_path(relative: str) -> str:
    return str(Path(__file__).resolve().parents[2] / relative)


HOOKS = (ParquetStatsHook(),)

CONFIG_LOADER_ARGS = {
    'base_env': 'base',
    'default_run_env': 'base',
    'custom_resolvers': {'oc.env': oc.env, 'forecast_path': forecast_path},
}
