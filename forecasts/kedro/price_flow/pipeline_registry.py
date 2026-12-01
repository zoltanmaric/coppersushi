"""Execute a historical price-feature replay and expose its datasets in Kedro-Viz."""
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from inspect import getsource
from datetime import date, datetime, timedelta

from kedro.pipeline import Node, Pipeline
from kedro.pipeline.preview_contract import TextPreview
import pandera.polars as pa
from pandera.typing.polars import DataFrame
import polars as pl
import pyarrow as arrow

from forecasts.inputs.input_types import Report
from forecasts.inputs.sources import BASELINE_INPUTS, load_prices
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.inputs.snapshot import price_revision_rows

from .monthly import calibrate_reference, forecast_quarters, train_catboost, training_examples
from forecasts.model.calendar import assemble_price_calendar
from forecasts.config import LAGS
from forecasts.inputs.prices import PriceHistory, PriceVersions, read_prices, select_history
from forecasts.market import BERLIN, cutoff, quarters, require_quarters
from forecasts.model.price_features import PriceFeatures, build_price_features
from forecasts.model.tables import Features


def register_pipelines() -> dict[str, Pipeline]:
    day = 'params:delivery_date'
    return {'__default__': Pipeline([
        Node(decode_smard_prices, 'smard_price_archive', 'decoded_prices',
             preview_fn=schema_preview(PriceHistory)),
        Node(build_price_snapshot, ['decoded_prices', 'archive_inventory'], 'price_snapshot',
             preview_fn=schema_preview(PriceVersions)),
        Node(candidate_versions, ['price_snapshot', day], 'candidate_prices',
             preview_fn=schema_preview(PriceVersions)),
        Node(eligible_versions, ['candidate_prices', day], 'eligible_prices',
             preview_fn=schema_preview(PriceVersions)),
        Node(price_history, ['eligible_prices', day], 'price_history',
             preview_fn=schema_preview(PriceHistory)),
        Node(delivery_quarters, day, 'delivery_quarters'),
        Node(price_features, ['price_history', 'delivery_quarters'], 'price_features',
             preview_fn=schema_preview(PriceFeatures)),
        Node(assemble_price_calendar, 'price_features', 'model_inputs',
             preview_fn=schema_preview(Features)),
        Node(training_examples, ['price_snapshot', day, 'run_settings'], 'training_rows'),
        Node(train_catboost, ['training_rows', 'run_settings'], 'monthly_model'),
        Node(calibrate_reference, ['price_snapshot', 'training_rows', day, 'run_settings'], 'seasonal_reference'),
        Node(forecast_quarters, ['model_inputs', 'monthly_model', 'seasonal_reference', 'run_settings'],
             'final_forecast'),
    ])}


def schema_preview(model: type[pa.DataFrameModel]) -> Callable[[], TextPreview]:
    """Show the declared output schema, including fields inherited from project models."""
    def preview() -> TextPreview:
        declarations = []
        for cls in model.__mro__:
            if cls is pa.DataFrameModel:
                break
            declarations.append(getsource(cls).rstrip())
        return TextPreview(content='\n\n'.join(declarations))
    return preview


def decode_smard_prices(archive: bytes) -> DataFrame[PriceHistory]:
    """Decode and deduplicate the archived weekly JSON price series."""
    prices = load_prices(BytesIO(archive))
    schema = {name: dtype.type for name, dtype in PriceHistory.to_schema().dtypes.items()}
    frame = pl.DataFrame(list(prices.items()), orient='row', schema=schema)
    return PriceHistory.validate(frame)


def build_price_snapshot(decoded: DataFrame[PriceHistory], inventory: Report) -> DataFrame[PriceVersions]:
    """Assign the registered archive's revision IDs and historical timing evidence."""
    source = BASELINE_INPUTS['prices']
    # The registered snapshot uses the original archive name, even in renamed local copies.
    original, = [entry for entry in inventory['payloads'] if entry['sha256'] == source['sha256']]
    raw_key = f"raw/prices/{source['sha256']}/{Path(original['path']).name}"
    evidence = {'source_update_utc': None, 'retrieved_at_utc': None,
                'timing_evidence': 'assumed', 'raw_key': raw_key}
    rows = price_revision_rows(decoded.select('valid_utc', 'price_eur_mwh').iter_rows(),
                               source['sha256'], evidence)
    return read_prices(validate('prices', arrow.Table.from_pylist(rows, schema=SCHEMAS['prices'])))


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
