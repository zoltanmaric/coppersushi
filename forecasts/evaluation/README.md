# Historical evaluation

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Model](../model/README.md) · [Tracked execution](../execution/README.md)

[The registered Kedro backtest](../pipelines/backtest/pipeline.py) builds point-in-time features for the complete period. [Training](fit_pipeline.py) expands the history at each training date and publishes a model version. [Forecasting](forecast_pipeline.py) reloads it for the delivery days it serves. [Scoring](scoring.py) joins the fixed forecasts to price actuals. The score compares the five-quantile price model and seasonal reference over the same delivery quarters. See the [evaluation contract and result](../../coppersushi-wiki/price-forecasting/evaluation.md) for metrics and interpretation.

```mermaid
flowchart TD
    collect["Collect declared sources"] --> snapshot[("Verified snapshot")]
    snapshot -->|Price revisions| features["Prepare features at each cutoff"]
    features -->|Training examples' features| train["Train scheduled model versions"]
    snapshot -->|Eligible price actuals| train
    train --> fits[("Model and reference artifacts")]
    fits --> predict["Forecast day-ahead prices"]
    features -->|Evaluation features| predict
    predict -->|Fixed quantiles and model version IDs| score["Score forecasts"]
    snapshot -->|Price actuals| score
    fits -->|Verify model version| score
    click collect "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/inputs/README.md"
    click features "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/model/README.md"
```

```sh
pixi run --locked python -m forecasts.evaluation --snapshot data/forecasts/loaded-snapshot --output data/forecasts/evaluations/baseline
```

Use a new output directory for different settings or inputs. A retry in the same directory checks the saved run settings, including the snapshot ID, before reading or writing evaluation artifacts. To collect new source evidence and evaluate it in one Kedro command, see [Backtest with a new snapshot](../pipelines/README.md#backtest-with-a-new-snapshot). `--config` defaults to the [registered run settings](../run-config.json), which specify the required snapshot ID and evaluation period. Follow a quarter from `features.parquet` into `evaluation_predictions.parquet` (before scoring) and `predictions.parquet` (with the price actual). Its `fold` locates the training window. Its `model_version_id` identifies the model and reference artifacts used to issue the row. The delivery interval inspector checks that identity against the saved bundle. Under `fit_labels/<fold>.parquet` and `training_rows/<fold>.parquet`, inspect the eligible source revisions and the paired examples used by both the price model and the seasonal reference. The report checks that the saved scored table covers every configured quarter with an observed target. It calculates both scores and raw quantile crossings from those rows and writes `report.json`. Missing eligible price history, training price actuals, or evaluation price actuals stops the run before it publishes a score. Use [tracked execution](../execution/README.md) to retain the run’s environment and register its outputs with MLflow.
