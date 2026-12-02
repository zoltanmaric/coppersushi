# Train and inspect one day-ahead forecast

The default Kedro pipeline trains a fit on its scheduled window and issues a delivery-day forecast. Run it from `forecasts/kedro`. Set `FORECAST_SNAPSHOT` to the verified snapshot directory and `FORECAST_RUN_CONFIG` to its bound settings. These default to `data/forecasts/loaded-snapshot` and `forecasts/run-config.json` in the repository. See the [snapshot runbook](../inputs/README.md) for collection and retrieval.

```sh
pixi run --manifest-path ../../pyproject.toml kedro run
pixi run --manifest-path ../../pyproject.toml kedro viz run --include-hooks
```

Open **training** and **inference** in the pipeline selector to inspect either job separately.

The named **training** and **inference** pipelines build or load a versioned fit for an individual delivery day. They read the same verified snapshot as the backtest. The published fit records the checksum of the exact price table used for training. Inference checks it against its snapshot before serving predictions. Standalone feature and training Parquets record their producing snapshot ID. Delivery tables also record the requested coverage policy. Regenerate retained inputs when the snapshot or coverage policy changes, or when their footer lacks that evidence. Expand feature preparation in either job to follow the same cutoff selection, lag matching and calendar join used by the backtest. To build only the inputs for prediction, run `kedro run --pipeline inference --to-outputs requested_price_features` with the same delivery date. After standalone training finishes, open **train_archive_fit.training_rows** for the saved feature values and labels used by that fit.

```mermaid
flowchart LR
    snapshot[("Verified price snapshot")] --> train["Train on price revisions"]
    snapshot --> infer["Forecast a delivery day"]
    train --> tables[("Training tables by fit version")]
    train --> fit[("Published model and reference by fit version")]
    fit --> infer
    infer --> forecast[("Forecast quarters with issuing fit ID")]
    tables --> viz["Inspect selected fit in Kedro-Viz"]
    fit --> viz
    forecast --> viz
```

Use `FORECAST_SNAPSHOT` and `FORECAST_RUN_CONFIG` to select the snapshot and its bound settings. An older standalone fit can be loaded when its configured snapshot contains the [audited original price table](../source_audit/verified-snapshot.json).

```sh
# From forecasts/kedro, with the verified snapshot and its config selected
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline training --params delivery_date=2026-09-30
# Set fit_id to the version printed after Published fit.
pixi run --manifest-path ../../pyproject.toml kedro run --pipeline inference --params delivery_date=2026-09-30 --load-versions "published_fit:$fit_id"
```

Viz opens the fit ID saved in the selected day’s **final_forecast**. Set `FORECAST_PUBLISHED_FIT` to inspect a fit before issuance or to select a different fit. For a different delivery date, launch Viz with the same `--params delivery_date=YYYY-MM-DD` used for inference. Restart Viz after changing the pin or publishing a new fit. A full training run saves each intermediate under the fit version. A selective retrain retains the exact training tables it reads, including explicitly pinned inputs. Viz shows the tables the new run produced or consumed. Upstream operations skipped by that run have no table for its version. If the saved forecast was issued with another fit, its preview shows both IDs. Clear the pin to return to the issuing fit. Fits created before the training tables were versioned can show their saved models and reference only.
