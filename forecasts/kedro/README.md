# Follow a historical forecast in Kedro-Viz

The default graph takes the registered SMARD ZIP through snapshot collection, one monthly fit and one Berlin delivery day. Click **smard_archive** for the ZIP directory. Its loader uses the same verified archive type as the snapshot collector. **decode_smard_prices** calls the collector's decoder.

From this directory:

```sh
export FORECAST_SMARD_ZIP=/absolute/path/to/inputs/prices.zip
export PYTHONPATH="$(git rev-parse --show-toplevel)"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r pyproject.toml
.venv/bin/kedro run
.venv/bin/kedro viz run
```

Open **training_rows** to inspect the eligible target next to its delivery quarter and features. Its producer shows the Pandera declaration used by monthly training. **fit_models** and **fit_reference** both consume this table. At inference, follow a `delivery_utc` from **price_features** to **model_inputs** and **final_forecast**. Each Parquet preview shows up to 100 rows and the stored column types. The final table includes the fit date, selected model, ordered quantiles and raw model outputs.

To exercise the saved fit across processes, run the two commands below in order. Supply the same delivery date to both. The catalog stores the model and seasonal reference under that date in `data/fits/`. The other tables show the most recent successful write to each path.

```sh
.venv/bin/kedro run --pipeline training --params delivery_date=2026-09-30
.venv/bin/kedro run --pipeline inference --params delivery_date=2026-09-30
```
