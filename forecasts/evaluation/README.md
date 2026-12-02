# Historical evaluation

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Model](../model/README.md) · [Tracked execution](../execution/README.md)

[evaluate()](workflow.py) builds point-in-time features, calls [forecast_delivery_days()](backtest.py) to fit and predict in expanding monthly windows, then passes fixed predictions and realised prices to [score_forecasts()](scoring.py). Both historical evaluation and the Kedro issuer use [the same forecast-row builder](../inference/prediction.py) before scoring or attaching the issued fit ID. The score compares the five-quantile price model and seasonal reference over the same delivery quarters. See the [evaluation contract and result](../../coppersushi-wiki/price-forecasting/evaluation.md) for metrics and interpretation.

```sh
pixi run --locked python -m forecasts.evaluation --snapshot data/forecasts/loaded-snapshot --output data/forecasts/evaluations/baseline
```

Use a new output directory. `--config` defaults to the [registered run settings](../run-config.json), which specify the required snapshot ID and evaluation period. The command writes `features.parquet`, fitted models, `predictions.parquet`, and `report.json`. Missing eligible price history, fit labels, or scoring truth stops the run before it publishes a score. Use [tracked execution](../execution/README.md) to retain the run’s environment and register its outputs with MLflow.

## Evaluate saved versions

The [saved-model evaluator](pipeline.py) selects monthly versions and [issues forecasts](forecast_pipeline.py) from a saved backtest's feature rows. The [scoring stage](score_pipeline.py) verifies the version on each forecast, joins the verified snapshot's price actuals, and compares the methods. [Run evaluation or inspect a delivery interval](../WORKFLOWS.md#evaluate-saved-model-versions).

```mermaid
flowchart LR
    saved[("Saved model versions")] -->|Eligible monthly versions| issue["Issue forecasts"]
    features[("Saved day-ahead features")] -->|Requested intervals| issue
    issue -->|Forecasts with version IDs| score["Score forecasts"]
    saved -->|Expected version per day| score
    snapshot[("Verified price snapshot")] -->|Price actuals| score
    score --> results[("Predictions and report")]
```
