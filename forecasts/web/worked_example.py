"""Rebuild the Observatory's two-quarter worked example from the pinned baseline."""
import argparse
from datetime import timedelta
import json
from pathlib import Path
import zipfile

import numpy as np
import polars as pl
import pyarrow.parquet as pq
from polars.testing import assert_frame_equal

from forecasts.config import RunConfig
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import read_prices, select_history
from forecasts.inputs.selection import InputReader
from forecasts.inputs.sources import load_prices
from forecasts.market import BERLIN, cutoff
from forecasts.model.features import build_day_features, feature_matrix
from forecasts.model.labels import select_labels
from forecasts.model.price_features import build_price_features
from forecasts.model.prediction import predict_day
from forecasts.model.tables import Features
from forecasts.model.training import load_models, select_training_data
from forecasts.provenance import ROOT, digest
from forecasts.inputs.schemas import PriceVersions


def build(run: Path, snapshot: Path, archive: Path) -> Report:
    """Replay the registered backtest's last scored day using its saved monthly fit."""
    receipt = json.loads((ROOT / 'forecasts/reports/evaluation.json').read_text())
    manifest = json.loads((run / 'manifest.json').read_text())
    if manifest['run_id'] != receipt['run_id'] or digest(run / 'report.json') != receipt['report_sha256']:
        raise ValueError('Provide the registered backtest run')
    config = RunConfig.from_dict(manifest['config'])
    day = config.end_exclusive - timedelta(days=1)
    fit_day = day.replace(day=1)
    fit_dir = run / 'models' / fit_day.isoformat()
    for path in [run / 'features.parquet', run / 'predictions.parquet', run / 'snapshot-manifest.json',
                 fit_dir / 'prices.cbm', fit_dir / 'reference.json', fit_dir / 'failures.json']:
        if digest(path) != manifest['artifacts'][str(path.relative_to(run))]:
            raise ValueError(f'Run artifact mismatch: {path.name}')
    inventory = json.loads((run / 'snapshot-manifest.json').read_text())
    price_file = snapshot / 'prices.parquet'
    if (inventory['snapshot_id'] != receipt['snapshot_id'] or digest(price_file) != inventory['files']['prices']['sha256']
            or digest(archive) != inventory['raw']['prices']['sha256']):
        raise ValueError('Source archive or price snapshot differs from the registered run')
    table = pq.read_table(price_file)
    reader = InputReader({'prices': table})
    daily = build_day_features(reader, day, require_complete=True)
    features = pl.read_parquet(run / 'features.parquet')
    assert_frame_equal(daily, features.filter(pl.col('delivery_date') == day).select(daily.columns),
                       rel_tol=config.tolerance.relative, abs_tol=config.tolerance.absolute)
    training = select_training_data(reader, Features.validate(features), fit_day, config.train_start)
    fields = config.features['prices']
    train_date = fit_day - timedelta(days=1)
    train_keys = training.rows.filter(pl.col('delivery_date') == train_date)['delivery_utc'].head(2).to_list()
    prior_keys = [t - timedelta(days=1) for t in daily['delivery_utc'].head(2)]
    selected = pl.col('valid_utc').is_in(prior_keys)
    stages = []

    def step(title: str, contract: str, description: str, owner: str, frame: pl.DataFrame,
             sample: pl.DataFrame | None = None) -> None:
        excerpt = frame.head(2) if sample is None else sample.head(2)
        stages.append(dict(title=title, contract=contract, description=description, owner=owner,
                           shape=list(frame.shape), columns={k: str(v) for k, v in frame.schema.items()},
                           rows=excerpt.to_dicts()))

    millis = {int(t.timestamp() * 1000) for t in prior_keys}
    with zipfile.ZipFile(archive) as source:
        for member in sorted(source.namelist()):
            if member.startswith('prices/') and member.endswith('.json') and member != 'prices/index.json':
                payload = json.loads(source.read(member))
                pairs = payload['series']
                matched = [pair for pair in pairs if pair[0] in millis]
                if len(matched) == 2:
                    names = ['epoch_ms', 'EUR/MWh']
                    step('Land the SMARD response', 'JSON series · pairs of numbers',
                         f'{member} inside the pinned ZIP. Each pair is a physical quarter and its auction price.',
                         'inputs/sources.py', pl.DataFrame(pairs, schema=names, orient='row'),
                         pl.DataFrame(matched, schema=names, orient='row'))
                    stages[-1]["json"] = {**payload, "series": matched}
                    break
        else:
            raise ValueError('Source pairs missing for the worked quarters')
    series = load_prices(archive)
    history_frame = pl.DataFrame({'valid_utc': list(series), 'price_eur_mwh': list(series.values())})
    step('Decode and deduplicate', 'PriceSeries = dict[datetime, float | None]',
         'Each key is the UTC start of a 15-minute delivery interval. The first example covers 22:00 up to 22:15 UTC. The loader converts epoch milliseconds to UTC and checks quarter boundaries. A dictionary lets it look up a quarter while reading successive files, keep equal duplicates once, and reject conflicting prices. The next step adds the columns needed for a versioned table.',
         'inputs/sources.py', history_frame, history_frame.filter(selected))
    versions = read_prices(table)
    step('Record version and timing evidence', 'list[Row] → pyarrow.Table → Parquet → DataFrame[PriceVersions]',
         'Collection means gathering the provider files and recording where they came from. Here the collector reads the saved SMARD ZIP and writes one price row per delivery quarter to prices.parquet. A snapshot freezes the input tables used for replay. Its manifest is the inventory: it lists the source archives, table schemas, row counts and file hashes so a later run can verify it read the same files.',
         'inputs/snapshot.py', versions, versions.filter(selected))
    if not versions.filter(selected)['price_eur_mwh'].to_list() == [series[t] for t in prior_keys]:
        raise ValueError('Source prices differ from saved versions')
    candidates = versions.filter(pl.col('valid_utc').dt.convert_time_zone(str(BERLIN)).dt.date() >= day - timedelta(days=14))
    eligible = select_history(PriceVersions.validate(candidates), day, cutoff(day))
    step('Select revisions at the issue cutoff', 'DataFrame[PriceVersions] → DataFrame[PriceVersions]',
         f'For {day}, start at D−14. Exclude delivery days on or after {day} and versions ineligible at {cutoff(day).isoformat()}. Keep the latest eligible update per quarter.',
         'inputs/prices.py', eligible, eligible.filter(selected))
    history = reader.price_history(day, cutoff(day), earliest_day=day - timedelta(days=14))
    step('Read the price history', 'PriceHistoryReader → DataFrame[PriceHistory]',
         'InputReader projects each selected version to its timestamp and price. Feature construction consumes this two-column contract.',
         'inputs/selection.py', history, history.filter(selected))
    lagged = build_price_features(history, daily['delivery_utc'].to_list())
    step('Align past quarters on the Berlin clock', 'DataFrame[PriceFeatures]',
         'Convert UTC to Berlin date and quarter index. Average repeated clock quarters, shift the date by 1, 2, 7 and 14 days, then left-join on date and quarter. Join daily mean, minimum and maximum for D−1 and D−7. Yesterday’s two observed prices are now price_lag_1.',
         'model/price_features.py', lagged)
    step('Add calendar and availability fields', 'pl.DataFrame → DataFrame[Features]',
         'Attach Berlin date, clock fold, UTC offset, issue cutoff, weekday, quarter, month and holiday. Flag each missing price and days with no lag coverage. These daily rows are reconstructed from the issue snapshot.',
         'model/calendar.py', daily)
    labels = select_labels(reader, fit_day)
    label_frame = pl.DataFrame({'valid_utc': list(labels), 'target': list(labels.values())})
    step('Select outcomes for monthly training', 'PriceSeries',
         f'Training switches to {train_date}. Its inputs closed at {cutoff(train_date).isoformat()}. Its targets are selected at the later monthly fit cutoff, {cutoff(fit_day).isoformat()}.',
         'model/labels.py', label_frame, label_frame.filter(pl.col('valid_utc').is_in(train_keys)))
    paired = training.rows.with_columns(pl.Series('target', training.targets))
    step('Pair historical inputs with eligible outcomes', 'TrainingData(rows: DataFrame[Features], targets: FloatArray)',
         'Filter history to the training window. Look up each target by delivery_utc, retaining row order. The table displays the two members side by side.',
         'model/training.py', paired, paired.filter(pl.col('delivery_date') == train_date))
    matrix = pl.DataFrame(feature_matrix(training.rows, fields), schema=list(fields), orient='row')
    step('Fit the monthly model', 'FloatArray X + FloatArray y → CatBoostRegressor (Predictor)',
         f'Select the configured columns in model order and cast to float64. X has {matrix.height:,} rows, y has one price per row. CatBoost fits five quantiles jointly and writes prices.cbm. Samples correspond to the two historical training rows above.',
         'model/training.py', matrix, matrix.filter(training.rows['delivery_date'] == train_date))
    ref = json.loads((fit_dir / 'reference.json').read_text())
    paired_errors = paired.select('delivery_utc', 'target', pl.mean_horizontal('price_lag_1','price_lag_7').alias('estimate')).with_columns(
        (pl.col('target') - pl.col('estimate')).alias('error'))
    step('Calibrate the seasonal comparison', 'list[float] · actual − seasonal estimate',
         f'Average available D−1 and D−7 prices. When both are missing use an eligible same-quarter median. Take five quantiles of actual minus estimate. The saved fit has {len(ref["medians"])} quarter medians, {ref["calibration_rows"]:,} calibration errors and {ref["excluded_rows"]} exclusions. Its offsets are {np.round(ref["offsets"], 4).tolist()} €/MWh.',
         'model/reference.py', paired_errors, paired_errors.filter(pl.col('delivery_utc').is_in(train_keys)))
    models = load_models(fit_dir, config)
    step('Load the monthly fit and form the daily matrix', 'FittedMonth → dict[str, Predictor] + Reference · FloatArray X',
         f'Reuse the model saved at models/{fit_day}/prices.cbm and its reference.json. The fit reports {len(training.rows):,} training rows and no failures. Return to the issue day with the same ordered columns as training.',
         'model/features.py', pl.DataFrame(feature_matrix(daily, fields), schema=list(fields), orient='row'))
    prediction = predict_day(daily, models, ref, config)
    saved = pl.read_parquet(run / 'predictions.parquet').filter(pl.col('delivery_date') == day)
    if not saved['delivery_utc'].equals(daily['delivery_utc']):
        raise ValueError('Saved predictions have a different delivery grid')
    for title, contract, description, values, prefix in [
        ('Predict five prices per quarter', 'Predictor.predict → FloatArray', 'Each column corresponds to one quantile of the CatBoost loss.', prediction.raw['prices'], 'prices_raw'),
        ('Order the model quantiles', 'FloatArray', f'Sort each row from low to high. DayForecast retains raw and ordered arrays, selected model prices, empty failure diagnostics and {prediction.crossings["prices"]} rows with crossed quantiles for this day.', prediction.ordered['prices'], 'prices'),
        ('Apply the fitted reference offsets', 'Reference → FloatArray', 'Add the five training error offsets to today’s lag-based estimate. Both methods use the same quarters.', prediction.ordered['reference'], 'reference')]:
        columns = [f'{prefix}_q{q}' for q in config.quantiles]
        np.testing.assert_allclose(values, saved.select(columns).to_numpy(), rtol=1e-9, atol=1e-6)
        step(title, contract, description, 'model/' + ('reference.py' if prefix == 'reference' else 'prediction.py'),
             pl.DataFrame(values, schema=columns, orient='row'))
    step('Assemble predictions before scoring', 'BacktestPredictions.rows · DataFrame[Predictions]',
         'Join the raw and ordered arrays to the delivery quarters. Keep the fit date, missing-input flags and selected method. This excerpt shows the final scored day.',
         'evaluation/backtest.py', saved.drop('target', 'target_missing'))
    step('Attach the realised price', 'EvaluationResult.rows · DataFrame[ScoredPredictions]',
         'The evaluator joins the realised auction price by UTC delivery quarter. Compare target with the five estimates saved for each method.',
         'evaluation/workflow.py', saved)
    step('Build historical features at each day’s cutoff', 'DataFrame[Features]',
         'The same price and calendar transforms run for each training day. These two saved rows show the last training day.',
         'model/features.py', training.rows, training.rows.filter(pl.col('delivery_date') == train_date))
    stages[9]['title'] = 'Project the training matrix'
    stages[9]['contract'] = 'FloatArray · training X'
    stages[11]['title'] = 'Project the delivery-day matrix'
    stages[11]['contract'] = 'FloatArray · inference X'
    model_path = fit_dir / 'prices.cbm'
    stages.append(dict(title='Fit CatBoost on X and y', contract='CatBoostRegressor · prices.cbm',
                       description='The fitted binary supplies the Predictor used for all September deliveries.',
                       owner='model/training.py', artifact=f'{model_path.name} · {model_path.stat().st_size:,} bytes',
                       checksum=digest(model_path)))
    stages.append(dict(title='Save the calibrated reference', contract='Reference · reference.json',
                       description='Two of the 96 quarter medians are shown, together with all five fitted offsets and the calibration counts.',
                       owner='model/reference.py', json={**ref, 'medians': dict(list(ref['medians'].items())[:2])}))
    truth = reader.realized_prices()
    truth_frame = pl.DataFrame({'delivery_utc': list(truth), 'target': list(truth.values())})
    step('Select the latest retained outcomes', 'PriceSeries',
         'Evaluation reads the realised prices independently after prediction.',
         'inputs/selection.py', truth_frame, truth_frame.filter(pl.col('delivery_utc').is_in(daily['delivery_utc'].head(2).to_list())))
    # Stable graph keys identify data products independently of reading order.
    products = (
        ('source', 'series'), ('series', 'prices'), ('versions', 'read_prices()'),
        ('eligible', 'select_history()'), ('history', 'history'), ('lags', 'prices'),
        ('features', 'build_day_features()'), ('labels', 'labels'), ('pairs', 'training'),
        ('train-x', 'feature_matrix()'), ('errors', 'errors'), ('daily-x', 'feature_matrix()'),
        ('raw', 'forecast.raw["prices"]'), ('ordered', 'forecast.ordered["prices"]'),
        ('reference-q', 'forecast.ordered["reference"]'), ('predictions', 'predictions.rows'),
        ('scored', 'result.rows'), ('training', 'training.rows'), ('model', 'models["prices"]'),
        ('reference', 'reference'), ('truth', 'reader.realized_prices()'),
    )
    for (key, name), stage in zip(products, stages, strict=True):
        stage.update(key=key, name=name)
    return dict(run=manifest['run_id'], snapshot=config.snapshot_id, fit=str(fit_day), day=str(day),
                training_day=str(train_date), stages=stages)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('run', 'snapshot', 'archive'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.run, args.snapshot, args.archive), default=str, indent=2, allow_nan=False))
