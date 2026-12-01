# Follow the daily forecast in Kedro-Viz

This local replay shows how historical DE–LU price revisions become forecasts for one Berlin delivery day. Kedro rebuilds the training examples, fits the monthly CatBoost model, calibrates the seasonal reference, and predicts every delivery quarter. Kedro-Viz reads their declared inputs and outputs and previews the Parquet tables saved by the run.

```text
SMARD ZIP → decode weekly JSON → price snapshot

source revisions → price history + delivery quarters → price features → model inputs ─┐
historical prices → paired training rows → monthly CatBoost model ───────────────────┼→ final forecast
                                        → seasonal calibration ─────────────────────┘
```

From this directory, set the path to the archived price ZIP in the [baseline inventory](../inputs/baseline-inputs.json), then run:

```sh
export FORECAST_SMARD_ZIP=/absolute/path/to/inputs/prices.zip
export PYTHONPATH="$(git rev-parse --show-toplevel)"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r pyproject.toml
.venv/bin/kedro run
.venv/bin/kedro viz run
```

Open **eligible_prices** and expand its preview. Each header shows the Polars type recorded in the table. Select its producing node, **eligible_versions**, to read the Pandera declaration and inherited fields. The preview shows up to 100 rows with source revision IDs, timing evidence and prices. Open the **price_features** dataset and compare its first two `price_lag_1` values. They refer to those same local clock quarters on the previous day. Follow **model_inputs** into **final_forecast**. Both tables start with the same two delivery timestamps. The five `prices_q…` columns give the CatBoost quantiles in EUR/MWh. The five `reference_q…` columns give the seasonal comparison.

On the other branch, **training_rows** pairs earlier features with their eligible price labels. For the September fit this branch ends on August 31. The two September 30 quarters first enter the fitted model at prediction time. Open **train_catboost** or **calibrate_reference** to see how each uses the training rows. Enable **Parameters** to inspect the delivery date.

The default day is 2026-09-30, the last day of the [registered backtest](../reports/evaluation.json). Set another day in `conf/base/parameters.yml` and rerun before opening the viewer. Each successful replay replaces the intermediate tables in this directory's ignored `data/` folder. Inspect results only after the run succeeds.
