# Early British auction comparison

The [frozen proposal and outcome](../../../wiki/price-forecasting/research/early-british-auction.md) links the data sources and lists the three local MLflow IDs. The [score table](control-scores.csv) contains the control metrics for each month and the full decision window. WIS, MAE and interval widths are in €/MWh. Coverage is a fraction.

## Replay

From the repository root, use the forecast runtime described in [tracked execution](../../execution/README.md). Point `BASELINE_RUN` to accepted forecast run `df111a196c10416aa61d2a15` and `BASELINE_SNAPSHOT` to its verified snapshot. Supply new output paths. The original runs used the worktree's default MLflow store and the archived baseline reproduction's Pixi runtime. Each attempt saves its installed package versions.

```sh
pixi run --locked python -m forecasts.evidence.early_british_auction.control "$BASELINE_RUN" "$BASELINE_SNAPSHOT" data/gb-control-replay
```

The private portable archive is `early-british-auction-0c15ca8b.tar.gz` under the local application data directory `~/Library/Application Support/Copper Sushi/forecast-research/`. Its SHA-256 is `b31ff0056ab670f824e32ca4a174025d46c9fb5007e4a3324059d3b3ad5afb2b`. It contains all three MLflow runs, their artifacts, original research code, input manifests and a per-file checksum manifest. It survives checkout removal.

To inspect the runs in MLflow, extract the bundle into an empty directory. Start MLflow **from the extraction directory** with `mlflow ui --backend-store-uri "sqlite:///$PWD/mlflow.db" --host 127.0.0.1`. Its artifact paths are relative to that directory.

To replay the source audit, extract `artifacts/0c15ca8bae974043801dcd5e0232806b/artifacts/inputs/source-responses.tar.gz` from the unpacked bundle into a second empty directory. Set `CAPTURES` to its absolute path. It contains the dated ECB query receipts, public endpoint diagnostics and two rendered EPEX page captures. Use the saved capture because the exchange's result URLs can show a different delivery day on a later visit.

```sh
pixi run --locked python -m forecasts.evidence.early_british_auction.audit data/gb-coverage-replay "$CAPTURES/rendered" --captured "$CAPTURES"
```

The candidate audit exits with failure after writing `research/coverage.csv` and `research/conclusion.json` to MLflow. The row ledger distinguishes the dates probed directly from dates absent in the recovered inventory. The private `inputs/gb-quarters.csv` records each recovered price, exchange update, source hash, FX date, currency conversion and UTC delivery interval. The table decoder has been verified only on the two ordinary June days. A full-year fit requires verified short- and long-day hour labels, including both repeated autumn hours. Omit `--captured` to refresh the HTTP and FX probes against the same supplied exchange tables.
