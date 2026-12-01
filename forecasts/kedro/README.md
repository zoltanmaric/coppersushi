# Follow a historical forecast in Kedro-Viz

The default graph takes the registered SMARD ZIP through snapshot collection, one scheduled fit and one Berlin delivery day. Click **smard_archive** for the ZIP directory. Its loader uses the same verified archive type as the snapshot collector. **decode_smard_prices** calls the collector's decoder.

A fresh clone needs the registered SMARD ZIP from the evidence holder, or read access to a snapshot bucket where the collector published its raw archive. The snapshot manifest records the object key under `raw.prices.key`. Set `FORECAST_SMARD_ZIP` to the local file. The [payload manifest](../evidence/payload-manifest.json) records the original archive as `inputs.zip`. A fresh download from the provider can contain different bytes.

From the repository root, verify the archive before running:

```sh
pixi install --locked
export FORECAST_SMARD_ZIP="${FORECAST_SMARD_ZIP:-$PWD/data/forecasts/inputs/prices.zip}"
expected=$(jq -er '.payloads[] | select(.path | endswith("/inputs.zip")) | .sha256' forecasts/evidence/payload-manifest.json)
printf '%s  %s\n' "$expected" "$FORECAST_SMARD_ZIP" | shasum -a 256 -c - || exit 1
cd forecasts/kedro
pixi run --manifest-path ../../pyproject.toml kedro run
pixi run --manifest-path ../../pyproject.toml kedro viz run --host 127.0.0.1 --port 18748
```

The **delivery_day** is the Berlin calendar date whose quarter-hour prices are being forecast. The monthly schedule maps that day to a **training_window**. Its exclusive end is the first delivery served by the fit, and its label cutoff is the issue deadline for that first delivery. Evaluation can start or stop mid-month. Each scored day uses the fit scheduled for the first of its calendar month. The default replay requests each training day and the forecast issue, and builds one **day_ahead_price_features** table. **train_model** takes rows inside the training window and joins eligible price labels. **select_forecast_quarters** takes the requested date and information cutoff from the same table and passes those rows to the fitted model.

Turn on **Show layers** to see **published_fit** and **final_forecast** together in **Models and forecasts**. **forecast_with_fit** writes the forecast quantiles and the version of the fit that produced them together.

The collapsed graph shows **prepare_price_history**, **build_day_ahead_price_features**, **train_model** and **forecast_delivery_day**. Expand the feature operation in the default run. **delivery_quarters** shows each physical UTC quarter and the information cutoff used to select price revisions. **price_lags** traces the matching observations, and **assemble_delivery_features** checks coverage when it joins prices to the calendar. The historical dates execute the same per-day feature operation. Standalone training builds only the historical rows. Standalone inference builds only the requested day.

Open **training_rows** to inspect the eligible target next to its delivery quarter and features. Its producer shows the Pandera declaration used by monthly training. **fit_models** and **fit_reference** both consume this table. At inference, follow a `delivery_utc` from **price_features** to **forecast_delivery_day.forecast_quarters** (saved in `model_inputs.parquet`) and **final_forecast**. All three are available after the run exits. Each Parquet preview shows up to 100 rows and the stored column types. After a successful run, `.viz/stats.json` supplies the full row count, column count and file size for the Parquet tables in that run. The final table includes the fit date, selected model, ordered quantiles and raw model outputs.

Open **lag_revisions** and pick a delivery UTC quarter and lag in days. Each row gives the physical source quarter, eligible revision ID, SMARD archive key and price used in that lag. Two matching source quarters on a repeated Berlin clock hour both contribute to the mean. A missing match leaves that lag null. **selected_price_revisions** includes the issue-time selection from which those matches came.

Training publishes the native models, reference and fit settings together as a version of **published_fit**. Open **published_fit** to see the fit ID, training window, file sizes, settings, reference calibration and failures. The viewer previews the catalog’s resolved version, normally the latest published fit. Match its ID against the forecast row when inspecting a historical run. Copy the version printed after `Published fit`. In a fresh process, pass that version to issue any delivery day in its fit window. Each **final_forecast** row records the version it used. Retraining creates another version. The trace and forecast tables are saved under `data/issues/<delivery date>/`. Reissuing the same delivery day replaces those tables.

```sh
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline training --params delivery_date=2026-09-30
# Set fit_id to the version printed by training.
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-29 --load-versions "published_fit:$fit_id"
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-30 --load-versions "published_fit:$fit_id"
```
