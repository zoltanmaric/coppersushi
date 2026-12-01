# Inspect a historical backtest in Kedro-Viz

The default graph is the evaluation pipeline. It builds point-in-time features for the configured history, fits on the scheduled dates, predicts each evaluation day using its scheduled fit, and scores the fixed predictions against realised prices. The [backtest CLI](../evaluation/README.md) runs the same graph.

Use the verified snapshot named in [run-config.json](../run-config.json). The default location is `data/forecasts/loaded-snapshot` in the repository root. Set `FORECAST_SNAPSHOT` to an absolute path for another location and `FORECAST_RUN_CONFIG` for another config. Choose a fresh output directory for each run. Keep these environment variables set when opening Viz in a separate process.

```sh
# From the repository root
export FORECAST_BACKTEST_OUTPUT="$PWD/data/forecasts/evaluations/my-backtest"
cd forecasts/kedro
pixi run --manifest-path ../../pyproject.toml kedro run
pixi run --manifest-path ../../pyproject.toml kedro viz run --host 127.0.0.1 --port 18748
```

Use one Viz server for this forecast project. The pipeline selector switches between the backtest, individual jobs and the saved-quarter inspector.

| Expand | Follow the data |
|---|---|
| **prepare_day_ahead_features** | Open the delivery quarters to see their information cutoffs. Follow the price-lag and Berlin calendar branches into the shared feature table. |
| **train_model** | Follow each training window from eligible price revisions to labelled examples, then through the price model and seasonal reference to the published fit record. The partition previews show the latest fit date. The saved files under `fit_labels/` and `training_rows/` cover every fit. |
| **forecast_delivery_days** | See which quarters were selected for prediction and which verified fit served them. **day_ahead_forecasts** contains the fixed quantiles before scoring. |
| **evaluate_forecasts** | Open **scored_predictions** to see those quantiles alongside the realised price. **evaluation_report** compares the model and reference on the same quarters. |

**published_fit_records** lists each fit’s effective dates and file fingerprints. To inspect an evaluation produced by the Python CLI, point `FORECAST_BACKTEST_OUTPUT` at its output and launch Viz without rerunning the backtest.

## Follow one quarter

Keep the same snapshot and output directory. Supply the physical start of a quarter with its UTC offset. For the registered run, Berlin midnight on September 30 is 22:00 UTC on September 29.

```sh
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inspect_quarter --params delivery_utc=2026-09-29T22:00:00Z
```

In Viz select **inspect_quarter** and open **quarter_trace**. The trace reads the saved feature row, forecast, score and fit evidence for that quarter. Its lag revisions are recovered from the verified snapshot using the feature cutoff. Historical SMARD publication times can be assumed. The trace reports the available evidence.

## Standalone training and inference

The named **training** and **inference** pipelines build or load a versioned fit for an individual delivery day. They use the registered SMARD ZIP. A fresh clone needs the registered SMARD ZIP from the evidence holder, or read access to a snapshot bucket where the collector published its raw archive. The snapshot manifest records the object key under `raw.prices.key`. Set `FORECAST_SMARD_ZIP` to the local file. The [payload manifest](../evidence/payload-manifest.json) records the original archive as `inputs.zip`. A fresh download from the provider can contain different bytes.

```sh
# From forecasts/kedro, with FORECAST_SMARD_ZIP set
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline training --params delivery_date=2026-09-30
# Use the version printed after Published fit.
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-30 --load-versions "published_fit:$fit_id"
```
