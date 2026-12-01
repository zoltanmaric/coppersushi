# Follow a historical forecast in Kedro-Viz

The default graph takes the registered SMARD ZIP through snapshot collection, one monthly fit and one Berlin delivery day. Click **smard_archive** for the ZIP directory. Its loader uses the same verified archive type as the snapshot collector. **decode_smard_prices** calls the collector's decoder.

From the repository root, install the locked Pixi environment, then enter the Kedro project:

```sh
pixi install --locked
export FORECAST_SMARD_ZIP="$PWD/data/forecasts/inputs/prices.zip"
cd forecasts/kedro
pixi run --manifest-path ../../pyproject.toml kedro run
pixi run --manifest-path ../../pyproject.toml kedro viz run --host 127.0.0.1 --port 18748
```

The **delivery_day** is the Berlin calendar date whose quarter-hour prices are being forecast. The monthly schedule maps that day to a **training_window**. Its exclusive end is the first delivery served by the fit, and its label cutoff is the issue deadline for that first delivery. Evaluation can start or stop mid-month. Each scored day uses the fit scheduled for the first of its calendar month. Both branches build the same feature schema. **training_window_features** spans earlier delivery days and is paired with eligible labels inside **train_model**. **delivery_day_features** covers the requested day and is passed to the fitted model for prediction.

Follow **price_snapshot** directly into historical features, monthly fitting, or delivery-day features. Expand **train_model** and open **fit_labels** to inspect the price revisions eligible at the fit cutoff. Training rows and reference calibration use that same selection. Expand **build_delivery_day_features** to inspect the observations, lag matches and calendar inputs for one issue. The monthly and daily forecast functions run those same Kedro operations in memory. The replay catalog persists their intermediate tables.

Blue borders mark training-window features and the monthly fit. Amber borders mark delivery-day features and the final forecast. Toggle **Show layers** to see the five data stages. Expand **build_delivery_day_features** to follow the calendar and price-lag branches to their join on `delivery_utc`.

Open **training_rows** to inspect the eligible target next to its delivery quarter and features. Its producer shows the Pandera declaration used by monthly training. **fit_models** and **fit_reference** both consume this table. At inference, follow a `delivery_utc` from **price_features** to **delivery_day_features** and **final_forecast**. Each Parquet preview shows up to 100 rows and the stored column types. After a successful run, `.viz/stats.json` supplies the full row count, column count and file size for the Parquet tables in that run. The final table includes the fit date, selected model, ordered quantiles and raw model outputs.

Open **lag_revisions** and pick a delivery UTC quarter and lag in days. Each row gives the physical source quarter, eligible revision ID, SMARD archive key and price used in that lag. Two matching source quarters on a repeated Berlin clock hour both contribute to the mean. A missing match leaves that lag null. **selected_price_revisions** includes the issue-time selection from which those matches came.

Training publishes the native models, reference and fit settings together as a version of **published_fit**. Open **published_fit** to see the fit ID, training window, file sizes, settings, reference calibration and failures. The viewer previews the catalog’s resolved version, normally the latest published fit. Match its ID against the forecast row when inspecting a historical run. Copy the version printed after `Published fit`. In a fresh process, pass that version to issue any delivery day in its fit window. Each **final_forecast** row records the version it used. The earlier `monthly_fit:<fit_id>` CLI pin resolves the same saved artifact. Retraining creates another version. The trace and forecast tables are saved under `data/issues/<delivery date>/`. Reissuing the same delivery day replaces those tables.

```sh
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline training --params delivery_date=2026-09-30
# Set fit_id to the version printed by training.
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-29 --load-versions "published_fit:$fit_id"
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-30 --load-versions "published_fit:$fit_id"
```
