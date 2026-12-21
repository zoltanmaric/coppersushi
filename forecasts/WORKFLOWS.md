# Forecast pipelines

The default [backtest](backtest/pipeline.py) builds point-in-time features, trains scheduled model versions and calls [evaluate_model_versions](evaluation/pipeline.py) to forecast and score the delivery days they serve. You can also run the evaluator directly against a saved backtest. [Training](training/pipeline.py) and [inference](inference/pipeline.py) run for individual delivery dates. The [registry](pipeline_registry.py) also exposes source collection and interval inspection.

Use the verified snapshot named in [run-config.json](run-config.json). The default location is `data/forecasts/loaded-snapshot` in the repository root. Set `FORECAST_SNAPSHOT` to an absolute path for another location and `FORECAST_RUN_CONFIG` for another config. Use a fresh output directory for a new snapshot or settings. The first run records both in `config.json` before any backtest node executes. Full and partial retries check that binding before using or replacing saved tables. Earlier runs with matching saved settings can be resumed. Keep these environment variables set when opening Viz in a separate process.

```sh
# From the repository root
export FORECAST_BACKTEST_OUTPUT="$PWD/data/forecasts/evaluations/my-backtest"
cd forecasts
pixi run --manifest-path ../pyproject.toml kedro run
pixi run --manifest-path ../pyproject.toml kedro viz run --include-hooks --host 127.0.0.1 --port 18748
```

Use one Viz server for this forecast project. The pipeline selector switches between the backtest, individual jobs and the delivery interval inspector.

| Expand | Follow the data |
|---|---|
| **prepare_delivery_intervals** | Open the delivery day requests to see which cutoffs each product uses. |
| **build_day_ahead_features** | Start at the delivery intervals. Follow the price-lag and Berlin calendar branches into the shared feature table. |
| **train_model_versions** | Open **backtest_windows** for each training window and the delivery days it serves. **training_price_actuals_by_window** and **training_examples_by_window** show the eligible price revisions and paired examples for each window. Training produces the price models and seasonal reference for each window. |
| **forecast_day_ahead_prices** | Open **evaluation_features** to see the model inputs selected for evaluation. **backtest.day_ahead_forecasts** contains the fixed quantiles before scoring. |
| **evaluate_forecasts** | Open **forecasts_with_actuals** to see those quantiles alongside the price actual. **evaluation_report** compares the model and reference on the same quarters. |

Training publishes the model and seasonal reference for each window. A selective run that fits models must recompute the required training partitions from the verified prices and features. Saved partitions remain available for inspection. Evaluation selects **scheduled_model_versions** once for the requested period. Forecasting and scoring read that same selection. Its Viz preview reads the selected IDs and serving dates from `scheduled_model_versions.json` in the evaluation output. To inspect an evaluation produced by the Python CLI, point `FORECAST_BACKTEST_OUTPUT` at its output and restart Viz with `--include-hooks`. On startup the catalog hook refreshes the Flowchart statistics from the selected files. Missing tables have no statistics. Workflow shows the latest recorded Kedro execution in this project. Restarting Viz or expanding a preview preserves that history. Running the `inspect_delivery_interval` pipeline records a new execution.

## Prepare an Observatory edition

Select `prepare_observatory_edition` in Kedro-Viz. Follow `archived_smard_editions` through revision selection into `observed_de_lu_prices`. The final node joins those prices to `witnessed_forecast` by UTC quarter and preserves gaps. The witness, SMARD collector and [archive-only backfill command](../coppersushi/pipelines/market_data/README.md#write-and-read-an-edition) run this graph. To reproduce a current published day from stored evidence, use its delivery date for both backfill date arguments.

## Score an issued forecast

Select `score_issued_forecast` in Kedro-Viz. Follow the witnessed edition and the selected truth snapshot into `issued_quarters_with_actuals`, then follow that matched result into `issued_forecast_scores`. Use the [issued scoring command](execution/README.md#issued-forecast-scores) to supply those inputs and publish the scores.

## Evaluate saved model versions

From `forecasts/`, select a source backtest and a fresh output directory. You can rerun an evaluation there with the same settings and source model manifest. For an older evaluation without `evaluation_source.json`, use a fresh directory for new results. Set `FORECAST_SNAPSHOT` to the verified snapshot named in the source config.

```sh
export FORECAST_RESTORE_MODELS="/absolute/path/to/saved-backtest/models"
export FORECAST_RUN_CONFIG="/absolute/path/to/saved-backtest/config.json"
export FORECAST_BACKTEST_OUTPUT="$PWD/data/saved-model-evaluation"
pixi run --manifest-path ../pyproject.toml kedro run --pipeline evaluate_model_versions
```

The evaluator reads **stored_model_versions** and **stored_day_ahead_features** from the source run, including its `features.parquet`. It validates the versions against the requested settings, selects the evaluation intervals, issues forecasts and joins verified price actuals for scoring. For a shorter evaluation, point `FORECAST_RUN_CONFIG` at a copy of the source settings with the desired evaluation dates. The saved features and scheduled model versions must cover those dates. Inspect forecasts, actuals and the report in the output directory. The source backtest owns the training examples and model files. Publication verifies the retained features against the training source and records checksums for the feature file and its price revisions. Evaluation verifies the saved feature checksum against its model records or tracked run manifest. For an older run without a feature checksum, evaluation reconstructs the features from its verified price snapshot and compares every row before forecasting.

## Backtest with a new snapshot

Use the **backtest_from_sources** pipeline in the same project. Its first operation collects the declared sources, verifies the saved snapshot and binds its ID to the run settings. Open **collected_snapshot** for the saved manifest, **verified_snapshot_prices** for a sample of the stored quarters, and **snapshot_run_config** for the settings used by the completed run. Both snapshot previews verify the saved snapshot against the output directory’s bound settings. The remaining operations are the default backtest. The run writes the bound settings to `config.json` in the evaluation output. A settings file for this pipeline can omit `snapshot_id`. If you reuse pinned settings, this pipeline explicitly replaces their snapshot ID with the newly collected one.

From `forecasts/`, choose fresh snapshot and result directories. The checked-in [declaration](snapshot-declaration.json) uses the three [registered archives](inputs/baseline-inputs.json) under the repository’s `data/forecasts/inputs/`.

```sh
export FORECAST_BACKTEST_OUTPUT="$PWD/data/new-evaluation"
export FORECAST_SNAPSHOT="$PWD/data/new-snapshot"
pixi run --manifest-path ../pyproject.toml kedro run --pipeline backtest_from_sources \
  --params="snapshot_path=$FORECAST_SNAPSHOT"
```

For another source, supply a JSON file with `--params="snapshot_path=$FORECAST_SNAPSHOT,snapshot_declaration=/absolute/path/to/source.json"`. Relative archive roots resolve from the declaration file.

| Source | Required declaration fields |
|---|---|
| `registered_archives` | `archive_root` containing the three checksum-pinned archives |
| `receipted_prices` | `archive_root` containing `inputs/prices.zip` with its retrieval receipt, plus `start` and `end_exclusive` |
| `download_prices` | `start` and `end_exclusive`. Kedro retrieves prices from SMARD and retains the original download under the snapshot’s `raw/` directory. |

Dates are ISO Berlin delivery dates. Include the price history needed by the configured lags. A failed collection leaves the snapshot destination unpublished. A weekly download error identifies the Berlin week and SMARD URL. The **source_backtest.day_ahead_features** table records the snapshot selected by collection. Once the settings bind successfully, the run saves them to `$FORECAST_BACKTEST_OUTPUT/config.json` before building features or fitting. If a later node fails, inspect the failing operation, keep the published snapshot, and retry with the pinned pipeline. For a retry after correcting an execution problem:

```sh
export FORECAST_RUN_CONFIG="$FORECAST_BACKTEST_OUTPUT/config.json"
export FORECAST_BACKTEST_OUTPUT="$PWD/data/retried-evaluation"
pixi run --manifest-path ../pyproject.toml kedro run
```

If binding itself failed, correct the settings and set their `snapshot_id` to the ID in `$FORECAST_SNAPSHOT/manifest.json` before using the pinned pipeline.

## Follow one delivery interval

The inspector requires a complete versioned backtest, such as a retained run from [the forecast workflow rebuild](https://github.com/zoltanmaric/coppersushi/pull/400). Standalone training and saved-model evaluation write only their own results. Set `FORECAST_BACKTEST_OUTPUT` to the **source backtest** that owns the training evidence, lag revisions, features and original forecasts. Use its verified snapshot and configuration. The inspector reads the saved run configuration from that output and verifies the snapshot against it. Supply the UTC-offset timestamp at the start of a delivery interval. For the registered run, Berlin midnight on September 30 is 22:00 UTC on September 29.

```sh
pixi run --manifest-path ../pyproject.toml kedro run --pipeline inspect_delivery_interval --params delivery_utc=2026-09-29T22:00:00Z
```

In Viz select **inspect_delivery_interval** and open **forecast_trace**. The trace reads the saved feature row, forecast, price actual and model version for that interval. It reads the retained lag matches and eligible revisions, verifies them against the snapshot, and follows a later training price actual to its saved training example when one exists. Historical SMARD publication times can be assumed. The trace reports the available evidence.

## Standalone training and inference

The [monthly fit command](monthly_fit.py) and [daily issue command](daily.py) run the same training and inference graphs with operational inputs. Monthly fitting audits the selected price history and publishes a model bundle. Daily issuance reads the bundle for the delivery month, applies the publication deadline, and records the edition. [Run these jobs](README.md#on-demand-day-ahead-forecast).

To change a feature for all three workflows, start at [feature construction](model/features.py). To change which price revision is eligible at a cutoff, follow [price selection](inputs/selection.py) into the source for that run. Replay uses the snapshot’s availability evidence. Daily issuance uses [witnessed market receipts](inputs/market_archive.py). Archive-backed monthly fitting [audits archive and frozen rows](inputs/training_editions.py) at each training cutoff.

The named **training** and **inference** pipelines train or load the model version serving the requested delivery day. They read the same verified snapshot as the backtest. The published model version records checksums for its native model files, reference, failure record and training price table. Loading the version verifies those files. Inference checks it against its snapshot before serving predictions. Standalone feature and training Parquets record their producing snapshot ID. Delivery tables also record the requested coverage policy. Regenerate retained inputs when the snapshot or coverage policy changes, or when their footer lacks that evidence. Expand feature preparation in either job to follow the same cutoff selection, lag matching and calendar join used by the backtest. To build only the inputs for prediction, run `kedro run --pipeline inference --to-outputs inference.day_ahead_features` with the same delivery date. After standalone training finishes, open **train_model_version.training_examples** for the features and price actuals used to train that version.

```mermaid
flowchart LR
    snapshot[("Verified price snapshot")] --> train["Train on price revisions"]
    snapshot --> infer["Forecast a delivery day"]
    train --> tables[("Training tables by model version")]
    train --> fit[("Published model version")]
    fit --> infer
    infer --> forecast[("Forecast intervals with model version ID")]
    tables --> viz["Inspect model version in Kedro-Viz"]
    fit --> viz
    forecast --> viz
```

Use `FORECAST_SNAPSHOT` and `FORECAST_RUN_CONFIG` to select the snapshot and its bound settings. Earlier manifests identify the training price table by checksum or by the [audited original snapshot](source_audit/verified-snapshot.json). Integrity checks on model and reference files require a manifest that records their checksums.

```sh
# From forecasts, with the verified snapshot and its config selected
pixi run --manifest-path ../pyproject.toml kedro run --pipeline training --params delivery_date=2026-09-30
# Set model_version_id to the ID printed after Published model version.
pixi run --manifest-path ../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-30 --load-versions "published_model_version:$model_version_id"
```

### Use a fit saved by the earlier project layout

The standalone store is `forecasts/data/`. When opening an existing checkout, copy the version you need from its previous store before running inference. From the repository root, with `fit_id` set to the original version:

```sh
mkdir -p forecasts/data/fits/monthly_fit
cp -Rn "forecasts/kedro/data/fits/monthly_fit/$fit_id" forecasts/data/fits/monthly_fit/
```

Keep the directory names under each version intact. For existing issued editions and training previews, copy the old `data/issues/` and `data/training/` trees to their matching locations under `forecasts/data/`. The `FORECAST_BACKTEST_OUTPUT` variable can point directly at an earlier backtest directory. Use the same verified snapshot and run settings when reopening saved artifacts.

Viz opens the model version identified in the selected day’s **inference.day_ahead_forecasts**. Set `FORECAST_PUBLISHED_FIT` to inspect a fit before issuance or to select a different fit. For a different delivery date, launch Viz with the same `--params delivery_date=YYYY-MM-DD` used for inference. Restart Viz after changing the pin or publishing a new fit. A full training run saves each intermediate under the fit version. A selective retrain retains the exact training tables it reads, including explicitly pinned inputs. Viz shows the tables the new run produced or consumed. Upstream operations skipped by that run have no table for its version. If the saved forecast was issued with another fit, its preview shows both IDs. Clear the pin to return to the issuing fit. Fits created before the training tables were versioned can show their saved models and reference only.
