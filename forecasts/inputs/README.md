# Forecast inputs

[Forecasts](../README.md) · [Model](../model/README.md) · [Evaluation](../evaluation/README.md)

[Snapshot collection](snapshot.py) validates and hashes provider archives, writes typed Parquet tables, and publishes the manifest last. Loading verifies the snapshot ID, hashes, row counts, and [normalized input models](schemas.py). Each model supplies its Parquet schema and manifest description. The [v1 compatibility test](tests/test_schemas.py) checks both against the frozen format. The manifest records the code revision, environment, and source retrieval evidence.

[ArchiveHistory](market_archive.py) supplies daily issuance with the free-source prices the shared archive could serve at the forecast cutoff. Each selected price links to its publisher evidence. For frozen snapshot replay, [InputReader](selection.py) selects eligible revisions under the snapshot’s recorded timing assumptions. Both readers supply the same price-history table to feature calculation. See the [point-in-time contract](../../coppersushi-wiki/price-forecasting/data-sources.md#point-in-time).

Monthly fitting can use [TrainingEditions](training_editions.py) to select archive prices and pin historical snapshot rows for eligible gaps. Its coverage report records the source, interval and cutoff of each selection. [Audit and fit commands](../README.md#on-demand-day-ahead-forecast).

## Trace a model input

The run's `selections/` Parquet dataset has two files. `features.parquet` records price-history reads at each example's cutoff. `fit.parquet` records reads for monthly labels and reference calibration. Filter by `request_day` and `valid_utc` to trace a price to its snapshot version and raw key. For a missing quarter, the record distinguishes an absent snapshot revision, the timing rules that rejected available candidates, and a selected revision with a missing value. These rows describe inputs to the model transforms, including their lookback windows. The resulting feature values are in the run's top-level `features.parquet`. Scoring reads the latest realized prices separately.

## Refresh a price snapshot

Run from the repository root. For November 25 delivery, require every Berlin quarter on November 11, 18, 23 and 24 (lags of 14, 7, 2 and 1 days). A missing quarter on a required date stops collection. Use `--start` and `--end-exclusive` for contiguous training history. Choose new paths for the raw archives and snapshot.

```sh
pixi run --locked python -m forecasts.snapshot refresh \
  --delivery-date 2026-11-25 \
  --data-root data/forecasts/new-raw --directory data/forecasts/new-snapshot
```

## Publish or load a fixed snapshot

Use AWS CLI v2, an authenticated local profile, and the [private input bucket](../infra/README.md). To collect the recorded year, put the three archives from the [baseline inventory](baseline-inputs.json) under `data/forecasts/`. Use `--data-root` to reuse archives from another checkout.

```sh
pixi run --locked python -m forecasts.snapshot --profile YOUR_LOCAL_PROFILE --bucket YOUR_PRIVATE_BUCKET collect --publish
pixi run --locked python -m forecasts.snapshot --profile YOUR_LOCAL_PROFILE --bucket YOUR_PRIVATE_BUCKET load SNAPSHOT_ID
```

Replace `SNAPSHOT_ID` with the ID printed at collection. The default region is `eu-west-1`. Use `--directory` on the subcommand to select a different snapshot path. Loading uses the published S3 objects directly.

[Audit archived weather, demand, and price coverage](../source_audit/README.md).
