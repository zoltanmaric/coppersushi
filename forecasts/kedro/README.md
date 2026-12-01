# Inspect the price features in Kedro-Viz

This local replay shows how historical DE–LU price revisions become lag features for one Berlin delivery day. Kedro executes five nodes. Kedro-Viz reads their declared inputs and outputs and previews the Parquet tables saved by the run.

```text
price snapshot → candidate revisions → eligible revisions → price history ─┐
delivery date  → UTC delivery quarters ──────────────────────────────────┴→ price features
```

From this directory, set the path to the normalized prices file from the [forecast snapshot](../inputs/README.md), then run:

```sh
export FORECAST_PRICE_PARQUET=/absolute/path/to/snapshot/prices.parquet
export PYTHONPATH="$(git rev-parse --show-toplevel)"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r pyproject.toml
.venv/bin/kedro run
.venv/bin/kedro viz run
```

Open **eligible_prices** and expand its preview. The two rows show source revision IDs, timing evidence and prices. Open the **price_features** dataset and compare its first two `price_lag_1` values. They refer to those same local clock quarters on the previous day. Enable **Parameters** in the sidebar to inspect the delivery date. Click a computation node to inspect its inputs, outputs and Python source.

The default day is 2026-09-30, the last day of the [registered backtest](../reports/evaluation.json). Set another day in `conf/base/parameters.yml` and rerun before opening the viewer. Each successful replay replaces the intermediate tables in this directory's ignored `data/` folder. Inspect results only after the run succeeds.
