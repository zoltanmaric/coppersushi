# Historical evaluation

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Model](../model/README.md) · [Tracked execution](../execution/README.md)

[evaluate()](workflow.py) builds point-in-time features, calls [forecast_months()](backtest.py) to fit and predict in expanding monthly windows, then passes fixed predictions and realised prices to [score_forecasts()](scoring.py). The score compares the five-quantile price model and seasonal reference over the same delivery quarters. See the [evaluation contract and result](../../coppersushi-wiki/price-forecasting/evaluation.md) for metrics and interpretation.

```sh
pixi run --locked python -m forecasts.evaluation --snapshot data/forecasts/loaded-snapshot --output data/forecasts/evaluations/baseline
```

Use a new output directory. `--config` defaults to the [registered run settings](../run-config.json), which specify the required snapshot ID and evaluation period. The command writes `features.parquet`, fitted models, `predictions.parquet`, and `report.json`. Missing eligible price history, fit labels, or scoring truth stops the run before it publishes a score. Use [tracked execution](../execution/README.md) to retain the run’s environment and register its outputs with MLflow.

## Trace a model input

The run's `selections/` Parquet dataset has two files. `features.parquet` records price-history reads at each example's cutoff. `fit.parquet` records reads for monthly labels and reference calibration. Filter by `request_day` and `valid_utc` to trace a price to its snapshot version and raw key. For a missing quarter, the record distinguishes an absent snapshot revision, the timing rules that rejected available candidates, and a selected revision with a missing value. These rows describe inputs to the model transforms, including their lookback windows. The resulting feature values are in the run's top-level `features.parquet`. Scoring reads the latest realized prices separately.
