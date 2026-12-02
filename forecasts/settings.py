"""Register the shared forecast catalog loader and Viz statistics hook."""
from forecasts.catalog import CONFIG_LOADER_ARGS as CONFIG_LOADER_ARGS, ReplayConfigLoader
from .hooks import PinnedBacktestHook, ReplayStatsHook, RetainTrainingInputsHook

CONFIG_LOADER_CLASS = ReplayConfigLoader
HOOKS = (PinnedBacktestHook(), RetainTrainingInputsHook(), ReplayStatsHook())
