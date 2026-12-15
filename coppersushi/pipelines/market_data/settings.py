"""Use the project’s Parquet row counts and file sizes in Kedro-Viz."""
from forecasts.hooks import ReplayStatsHook

HOOKS = (ReplayStatsHook(),)
