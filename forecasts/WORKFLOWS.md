# Forecast pipelines

The [registry](pipeline_registry.py) exposes [training](training/pipeline.py) and [inference](inference/pipeline.py). The default command trains and issues the requested delivery day. Both workflows share the delivery interval and day-ahead feature graphs. See [forecast terms](ONTOLOGY.md).

## Standalone training and inference

The [monthly fit command](monthly_fit.py) and [daily issue command](daily.py) run the same training and inference graphs with operational inputs. Monthly fitting audits the selected price history and publishes a model bundle. Daily issuance reads the bundle for the delivery month, applies the publication deadline, and records the edition. [Run these jobs](README.md#on-demand-day-ahead-forecast).

To change a feature for training and inference, start at [feature construction](model/features.py). To change which price revision is eligible at a cutoff, follow [price selection](inputs/selection.py) into the source for that run. Replay uses the snapshot’s availability evidence. Daily issuance uses [witnessed market receipts](inputs/market_archive.py). Archive-backed monthly fitting [audits archive and frozen rows](inputs/training_editions.py) at each training cutoff.

The named **training** and **inference** pipelines train or load the model version serving the requested delivery day. Both read the configured verified snapshot. The published model version records checksums for its native model files, reference, failure record and training price table. Loading the version verifies those files. Inference checks it against its snapshot before serving predictions. Standalone feature and training Parquets record their producing snapshot ID. Delivery tables also record the requested coverage policy. Regenerate retained inputs when the snapshot or coverage policy changes, or when their footer lacks that evidence. Expand feature preparation in either job to follow the same cutoff selection, lag matching and calendar join. To build only the inputs for prediction, run `kedro run --pipeline inference --to-outputs inference.day_ahead_features` with the same delivery date. After standalone training finishes, open **train_model_version.training_examples** for the features and price actuals used to train that version.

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

Keep the directory names under each version intact. For existing issued editions and training previews, copy the old `data/issues/` and `data/training/` trees to their matching locations under `forecasts/data/`. Use the same verified snapshot and run settings when reopening saved artifacts.

Viz opens the model version identified in the selected day’s **inference.day_ahead_forecasts**. Set `FORECAST_PUBLISHED_FIT` to inspect a fit before issuance or to select a different fit. For a different delivery date, launch Viz with the same `--params delivery_date=YYYY-MM-DD` used for inference. Restart Viz after changing the pin or publishing a new fit. A full training run saves each intermediate under the fit version. A selective retrain retains the exact training tables it reads, including explicitly pinned inputs. Viz shows the tables the new run produced or consumed. Upstream operations skipped by that run have no table for its version. If the saved forecast was issued with another fit, its preview shows both IDs. Clear the pin to return to the issuing fit. Fits created before the training tables were versioned can show their saved models and reference only.
