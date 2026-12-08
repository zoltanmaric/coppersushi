# Forecast evaluation

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Model](../model/README.md) · [Tracked execution](../execution/README.md)

## Historical evaluation

The [backtest](../backtest/pipeline.py) prepares point-in-time features and [trains scheduled model versions](../backtest/training.py). Its final stage, [evaluate_model_versions](pipeline.py), also runs on its own. Both paths use the same [forecasting](forecast_pipeline.py) and [scoring](score_pipeline.py) nodes. The report compares the price model and seasonal reference over the same delivery intervals. [Evaluation contract and result](../../coppersushi-wiki/price-forecasting/evaluation.md)

```mermaid
flowchart TD
    snapshot[("Verified price snapshot")] --> backtest["Backtest · prepare features and train"]
    backtest --> artifacts[("Saved day-ahead features and model versions")]
    artifacts -->|Feature rows and verified versions| predict["Forecast evaluation intervals"]
    predict -->|Fixed forecasts and model version IDs| score["Score forecasts"]
    snapshot -->|Price actuals| score
    artifacts -->|Pinned model versions| score
    score --> results[("Predictions and evaluation report")]
    click snapshot "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/inputs/README.md"
    click backtest "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/WORKFLOWS.md"
    click predict "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/WORKFLOWS.md#evaluate-saved-model-versions"
```

[Run the evaluator on saved artifacts](../WORKFLOWS.md#evaluate-saved-model-versions). To build and evaluate a fresh backtest from the repository root:

```sh
pixi run --locked python -m forecasts.evaluation --snapshot data/forecasts/loaded-snapshot --output data/forecasts/evaluations/baseline
```

Use a new output directory for different settings or inputs. A retry in the same directory checks the saved run settings, including the snapshot ID, before reading or writing evaluation artifacts. To collect new source evidence and evaluate it in one Kedro command, see [Backtest with a new snapshot](../WORKFLOWS.md#backtest-with-a-new-snapshot). `--config` defaults to the [registered run settings](../run-config.json), which specify the required snapshot ID and evaluation period. Follow a quarter from `features.parquet` into `evaluation_predictions.parquet` (before scoring) and `predictions.parquet` (with the price actual). Its `fold` locates the training window. Its `model_version_id` identifies the model and reference artifacts used to issue the row. The delivery interval inspector checks that identity against the saved bundle. Under `fit_labels/<fold>.parquet` and `training_rows/<fold>.parquet`, inspect the eligible source revisions and the paired examples used by both the price model and the seasonal reference. The report checks that the saved scored table covers every configured quarter with an observed target. It calculates both scores and raw quantile crossings from those rows and writes `report.json`. Missing eligible price history, training price actuals, or evaluation price actuals stops the run before it publishes a score. Use [tracked execution](../execution/README.md) to retain the run’s environment and register its outputs with MLflow.

## Issued forecasts

```mermaid
flowchart TD
    editions[("Edition and first-read receipt · S3")] --> validate["Issued-quality command · verify inputs"]
    truth[("Frozen truth snapshot")] --> validate
    validate -->|Forecast quantiles and realised price revisions| score["Score issued forecast · Kedro"]
    score -->|Both methods on matched quarters| publish["Issued-quality command · publish scores"]
    validate -->|Fit receipt and truth manifest| publish
    publish -->|Metrics and version tags| app["SageMaker MLflow App · issued quality"]
    publish -->|Fit receipt and truth manifest| artifacts[("MLflow artifacts · private S3")]
    click score "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/WORKFLOWS.md#score-an-issued-forecast"
    click publish "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/execution/README.md#issued-forecast-scores"
```

[Run the issued-quality command](../execution/README.md#issued-forecast-scores) · [Trace the executable graph](../WORKFLOWS.md#score-an-issued-forecast)
