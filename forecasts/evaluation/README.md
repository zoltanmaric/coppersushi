# Historical evaluation

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Model](../model/README.md) · [Tracked execution](../execution/README.md)

[The registered Kedro backtest](../pipelines/backtest/pipeline.py) builds point-in-time features for the complete period. [Training](fit_pipeline.py) expands the history at each refit date and publishes the fit. [Forecasting](forecast_pipeline.py) reloads it for the delivery days it serves. [Scoring](scoring.py) joins the fixed forecasts to realised prices. The score compares the five-quantile price model and seasonal reference over the same delivery quarters. See the [evaluation contract and result](../../coppersushi-wiki/price-forecasting/evaluation.md) for metrics and interpretation.

```mermaid
flowchart TD
    collect["Collect declared sources"] --> snapshot[("Verified snapshot")]
    snapshot -->|Price revisions| features["Prepare features at each cutoff"]
    features -->|Training examples' features| train["Train scheduled fits"]
    snapshot -->|Eligible labels| train
    train --> fits[("Model and reference artifacts")]
    fits --> predict["Forecast delivery days"]
    features -->|Delivery quarters' features| predict
    predict -->|Fixed quantiles and fit IDs| score["Score forecasts"]
    snapshot -->|Realised prices| score
    fits -->|Verify issuing fit| score
    click collect "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/inputs/README.md"
    click features "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/model/README.md"
```

```sh
pixi run --locked python -m forecasts.evaluation --snapshot data/forecasts/loaded-snapshot --output data/forecasts/evaluations/baseline
```

Use a new output directory for different settings or inputs. A retry in the same directory checks the saved run settings, including the snapshot ID, before reading or writing evaluation artifacts. To collect new source evidence and evaluate it in one Kedro command, see [Backtest with a new snapshot](../pipelines/README.md#backtest-with-a-new-snapshot). `--config` defaults to the [registered run settings](../run-config.json), which specify the required snapshot ID and evaluation period. Follow a quarter from `features.parquet` into `evaluation_predictions.parquet` (before scoring) and `predictions.parquet` (with the realised target). Its `fold` locates the scheduled fit; its `fit_id` identifies the model and reference artifacts used to issue the row. The quarter inspector checks that identity against the saved bundle. Under `fit_labels/<fold>.parquet` and `training_rows/<fold>.parquet`, inspect the eligible source revisions and the paired examples used by both the price model and the seasonal reference. The report checks that the saved scored table covers every configured quarter with an observed target. It calculates both scores and raw quantile crossings from those rows and writes `report.json`. Missing eligible price history, fit labels, or scoring truth stops the run before it publishes a score. Use [tracked execution](../execution/README.md) to retain the run’s environment and register its outputs with MLflow.
