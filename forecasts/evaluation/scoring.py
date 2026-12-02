"""Five-quantile scores and paired uncertainty over whole local days."""
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import cast

import numpy as np
from numpy.typing import ArrayLike
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.model.version import PRICE_MODEL
from forecasts.config import BootstrapSettings, PRICE_MISSING_FIELDS, PRICE_UNAVAILABLE, QUANTILES as FIXED_QUANTILES, RunConfig
from forecasts.inference.contracts import VersionedPredictions
from forecasts.evaluation.contracts import BacktestPredictions, EvaluationResult, ForecastsWithActuals, ScoredPredictions
from forecasts.inputs.input_types import PriceSeries, Report
from forecasts.inputs.sources import TIMING
from forecasts.market import BERLIN, quarters, require_quarters
from forecasts.model.contracts import FloatArray
from forecasts.model.coverage import structural_lag_gap


QUANTILES = np.array(FIXED_QUANTILES)


def score_forecasts(backtest: BacktestPredictions, truth: PriceSeries, config: RunConfig) -> EvaluationResult:
    """Score the unversioned predictions emitted by a tracked monthly backtest."""
    if backtest.failures:
        raise ValueError(f"Static scoring rejects prediction failures: {backtest.failures[0]}")
    _require_scoring_quarters(backtest.rows, config, config.model_method)
    _require_realised_prices(truth, config.evaluation_start, config.end_exclusive)
    predictions = ScoredPredictions.validate(_join_truth(backtest.rows, truth))
    return EvaluationResult(predictions, _summary(predictions, backtest.folds, backtest.crossing_rows, config))


def match_price_actuals(rows: DataFrame[VersionedPredictions], truth: PriceSeries,
                          config: RunConfig) -> DataFrame[ForecastsWithActuals]:
    """Pair every fixed forecast with its realised price after checking coverage."""
    _require_scoring_quarters(rows, config)
    _require_realised_prices(truth, config.evaluation_start, config.end_exclusive)
    return ForecastsWithActuals.validate(_join_truth(rows, truth))


def _require_scoring_quarters(rows: pl.DataFrame, config: RunConfig, selected_model: str = PRICE_MODEL) -> None:
    require_quarters(rows["delivery_utc"], config.evaluation_start, config.end_exclusive,
                     "Evaluation forecast delivery grid")
    if not rows["delivery_date"].equals(rows["delivery_utc"].dt.convert_time_zone("Europe/Berlin").dt.date()):
        raise ValueError("Scored delivery date differs from its physical Berlin quarter")
    fallback = rows.filter((pl.col("selected_model") != selected_model) | (pl.col("fallback_reason") != ""))
    if not fallback.is_empty():
        row = fallback.select("delivery_date", "selected_model", "fallback_reason").row(0, named=True)
        raise ValueError(f"Static scoring rejects a fallback on {row['delivery_date']}: "
                         f"{row['selected_model']} {row['fallback_reason']}")
    _require_recorded_inputs(rows)


def _count_quantile_crossings(raw: FloatArray) -> int:
    """Count quarters with at least one pair of adjacent quantiles out of order."""
    return int((np.diff(raw, axis=1) < 0).any(axis=1).sum())


def evaluation_summary(predictions: DataFrame[ForecastsWithActuals], folds: list[Report], config: RunConfig) -> Report:
    """Compare model and reference forecasts on the same realised delivery quarters."""
    predictions = ForecastsWithActuals.validate(predictions)
    _require_scoring_quarters(predictions, config)
    missing = predictions.filter(pl.col("target_missing") == 1)
    if missing.height:
        first = cast(datetime, missing["delivery_utc"].min())
        raise ValueError(f"Missing realised scoring target for {missing.height} quarters, first {first.isoformat()}")
    crossings = {name: _count_quantile_crossings(predictions.select(
        [f"{name}_raw_q{q}" for q in config.quantiles]).to_numpy()) for name in config.features}
    return _summary(predictions, folds, crossings, config)


def _summary(predictions: DataFrame[ForecastsWithActuals] | DataFrame[ScoredPredictions], folds: list[Report],
             crossings: dict[str, int], config: RunConfig) -> Report:
    names = [config.model_method, "reference"]
    monthly: Report = {}
    grouped = predictions.with_columns(pl.col("delivery_date").dt.strftime("%Y-%m").alias("_month"))
    for (month,), subset in grouped.partition_by("_month", as_dict=True, maintain_order=True).items():
        rows = cast(DataFrame[ForecastsWithActuals], subset.drop("_month"))
        monthly[month] = {
            "delivery_rows": len(rows), "missing_truth": 0,
            "forecast_coverage": 1., "metrics": _method_scores(rows, names, config)}
    report = {
        "model_method": config.model_method,
        "metrics": _method_scores(predictions, names, config), "breakdowns": {"month": monthly},
        "comparison": paired_blocks(
            predictions["target"].to_numpy(),
            {name: predictions.select([f"{name}_q{q}" for q in config.quantiles]).to_numpy() for name in names},
            predictions["delivery_date"].to_list(), config.bootstrap),
        "delivery_rows": len(predictions), "scored_rows": len(predictions),
        "missing_truth": 0, "forecast_coverage": 1.,
        "fallback_rows": {}, "prediction_failures": [],
        "raw_crossing_rows": crossings,
        "raw_crossing_fraction": {name: count / len(predictions) for name, count in crossings.items()},
        "folds": folds, "timing_limits": {"prices": TIMING["prices"]},
        "limitations": ["Retrospective single-year evaluation; January–September 2026 was inspected in the earlier baseline.",
                        "Historical price availability is assumed.",
                        "Intervals are marginal per quarter; no trading-profitability or daily-readiness claim."]}
    return report


def wis(y: ArrayLike, q: ArrayLike) -> FloatArray:
    """Return weighted interval score per quarter; lower is better, in €/MWh."""
    y, q = np.asarray(y), np.asarray(q)
    error = y[:, None] - q
    return 2 * np.mean(np.maximum(QUANTILES * error, (QUANTILES - 1) * error), axis=1)


def metrics(y: ArrayLike, q: ArrayLike, days: Sequence[date]) -> dict[str, float | int]:
    """Score five ordered quantiles against common available outcomes."""
    y, q = np.asarray(y), np.asarray(q)
    if not len(y):
        return {"rows": 0}
    if q.shape != (len(y), 5) or not np.isfinite(q).all() or (np.diff(q, axis=1) < 0).any():
        raise ValueError("Expected five ordered finite quantiles per target")
    covered = (y[:, None] >= q[:, [1, 0]]) & (y[:, None] <= q[:, [3, 4]])
    daily = defaultdict(list)
    for day, pair in zip(days, covered):
        daily[day].append(pair)
    return {"rows": len(y), "days": len(daily), "wis": float(np.mean(wis(y, q))),
            "median_mae": float(np.mean(abs(y - q[:, 2]))),
            "median_rmse": float(np.sqrt(np.mean((y - q[:, 2]) ** 2))),
            "coverage_50": float(covered[:, 0].mean()), "coverage_95": float(covered[:, 1].mean()),
            "width_50": float(np.mean(q[:, 3] - q[:, 1])), "width_95": float(np.mean(q[:, 4] - q[:, 0])),
            "daily_coverage_50": float(np.mean([np.mean(v, axis=0)[0] for v in daily.values()])),
            "daily_coverage_95": float(np.mean([np.mean(v, axis=0)[1] for v in daily.values()]))}


def paired_blocks(y: FloatArray, predictions: dict[str, FloatArray], days: Sequence[date],
                  settings: BootstrapSettings) -> Report:
    """Moving blocks cannot cross missing dates; quarter counts weight sampled scores."""
    unique = sorted(set(days))
    length = settings.block_days
    blocks = [unique[i:i + length] for i in range(len(unique) - length + 1)
              if all(unique[i + j] == unique[i] + timedelta(days=j)
                     for j in range(length))]
    differences = {name: float(np.mean(wis(y, q) - wis(y, predictions["reference"])))
                   for name, q in predictions.items() if name != "reference"}
    if not blocks:
        return {name: {"wis_difference": difference, "ci_95": None,
                       "ci_unavailable_reason": f"No contiguous block of {length} delivery days"}
                for name, difference in differences.items()}
    sums = {}
    for name, q in predictions.items():
        daily: dict[date, list[float]] = defaultdict(lambda: [0., 0])
        for day, score in zip(days, wis(y, q)):
            daily[day][0] += score
            daily[day][1] += 1
        sums[name] = daily
    rng = np.random.default_rng(settings.seed)
    draws: dict[str, list[float]] = {n: [] for n in predictions if n != "reference"}
    for _ in range(settings.samples):
        sampled = [d for i in rng.integers(len(blocks), size=(len(unique) + length - 1) // length)
                   for d in blocks[i]][:len(unique)]
        scores = {n: sum(v[d][0] for d in sampled) / sum(v[d][1] for d in sampled) for n, v in sums.items()}
        for name in draws:
            draws[name].append(scores[name] - scores["reference"])
    return {n: {"wis_difference": differences[n],
                "ci_95": np.quantile(values, [.025, .975]).tolist()}
            for n, values in draws.items()}


def _require_realised_prices(truth: Mapping[datetime, float | None], start: date, end: date) -> None:
    """Check that a registered scoring period has every realised price."""
    require_quarters((timestamp for timestamp in quarters(start, end) if truth.get(timestamp) is not None),
                     start, end, "Realised SMARD prices for scoring")


def _require_recorded_inputs(rows: pl.DataFrame) -> None:
    """Reject missing inputs recorded during prediction before starting scoring."""
    flags = [*PRICE_MISSING_FIELDS, PRICE_UNAVAILABLE]
    missing = rows.filter(pl.any_horizontal(pl.col(flags) == 1))
    for row in missing.select("delivery_date", "delivery_utc", *flags).iter_rows(named=True):
        local = row["delivery_utc"].astimezone(BERLIN)
        day = row["delivery_date"]
        quarter = local.hour * 4 + local.minute // 15
        for flag in flags:
            name = flag.removesuffix("_missing")
            if row[flag] and not structural_lag_gap(name, day, quarter):
                raise ValueError(f"Static scoring rejects missing input {name} on {day} at {row['delivery_utc']}")


def _join_truth(rows: pl.DataFrame, truth: PriceSeries) -> pl.DataFrame:
    outcomes = pl.DataFrame({"delivery_utc": list(truth), "target": list(truth.values())},
                            schema={"delivery_utc": pl.Datetime("us", "UTC"), "target": pl.Float64})
    joined = rows.join(outcomes, on="delivery_utc", how="left", maintain_order="left").with_columns(
        pl.col("target").is_null().cast(pl.Int64).alias("target_missing"))
    return joined


def _method_scores(rows: DataFrame[ForecastsWithActuals] | DataFrame[ScoredPredictions], names: Sequence[str], config: RunConfig) -> Report:
    return {name: metrics(rows["target"].to_numpy(),
                          rows.select([f"{name}_q{q}" for q in config.quantiles]).to_numpy(),
                          rows["delivery_date"].to_list()) for name in names}
