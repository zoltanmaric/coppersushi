"""Execute a historical price-feature replay and expose its datasets in Kedro-Viz."""
from datetime import date, datetime, timedelta

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import LAGS
from forecasts.inputs.prices import PriceHistory, PriceVersions, read_prices, select_history
from forecasts.market import BERLIN, cutoff, quarters, require_quarters
from forecasts.model.price_features import build_price_features


def register_pipelines() -> dict[str, Pipeline]:
    day = 'params:delivery_date'
    return {'__default__': Pipeline([
        Node(candidate_versions, ['price_snapshot', day], 'candidate_prices'),
        Node(eligible_versions, ['candidate_prices', day], 'eligible_prices'),
        Node(price_history, ['eligible_prices', day], 'price_history'),
        Node(delivery_quarters, day, 'delivery_quarters'),
        Node(price_features, ['price_history', 'delivery_quarters'], 'price_features'),
    ])}


def candidate_versions(snapshot: pl.DataFrame, delivery_date: str) -> DataFrame[PriceVersions]:
    """Keep the lag window and show the nearest day's opening quarters first."""
    day = date.fromisoformat(delivery_date)
    versions = read_prices(snapshot.to_arrow())
    local_day = pl.col('valid_utc').dt.convert_time_zone(str(BERLIN)).dt.date()
    return versions.filter(local_day.is_between(day - timedelta(days=max(LAGS)), day, closed='left')).sort(
        local_day, 'valid_utc', descending=[True, False], maintain_order=True)


def eligible_versions(candidates: DataFrame[PriceVersions], delivery_date: str) -> DataFrame[PriceVersions]:
    """Select the available revision of each quarter at the historical issue cutoff."""
    day = date.fromisoformat(delivery_date)
    return select_history(candidates, day, cutoff(day))


def price_history(eligible: DataFrame[PriceVersions], delivery_date: str) -> DataFrame[PriceHistory]:
    """Require price coverage on all lag days before projecting the history columns."""
    day = date.fromisoformat(delivery_date)
    history = PriceHistory.validate(eligible.select('valid_utc', 'price_eur_mwh'))
    observations = set(history.drop_nulls()['valid_utc'])
    for lag in LAGS:
        start = day - timedelta(days=lag)
        stop = start + timedelta(days=1)
        require_quarters((q for q in quarters(start, stop) if q in observations), start, stop,
                         f'Eligible D-{lag} prices for {day} at {cutoff(day).isoformat()}')
    return history


def delivery_quarters(delivery_date: str) -> pl.DataFrame:
    """Generate the physical UTC quarters belonging to the Berlin delivery day."""
    day = date.fromisoformat(delivery_date)
    return pl.DataFrame({'delivery_utc': list(quarters(day, day + timedelta(days=1)))})


def price_features(history: DataFrame[PriceHistory], delivery: pl.DataFrame) -> pl.DataFrame:
    """Calculate lag prices and daily summaries for each delivery quarter."""
    times: list[datetime] = delivery['delivery_utc'].to_list()
    return build_price_features(history, times)
