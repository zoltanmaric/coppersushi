# Early British auction comparison

The [frozen proposal and outcome](../../../wiki/price-forecasting/research/early-british-auction.md) links the data sources and lists the three local MLflow IDs. The [score table](control-scores.csv) contains the control metrics for each month and the full decision window. WIS, MAE and interval widths are in €/MWh. Coverage is a fraction.

## Replay

From the repository root, use the forecast runtime described in [tracked execution](../../execution/README.md). Point `BASELINE_RUN` to accepted forecast run `df111a196c10416aa61d2a15` and `BASELINE_SNAPSHOT` to its verified snapshot. Supply new output paths. The original runs used the worktree's default MLflow store and the archived baseline reproduction's Pixi runtime. Each attempt saves its installed package versions.

```sh
pixi run --locked python -m forecasts.evidence.early_british_auction.control "$BASELINE_RUN" "$BASELINE_SNAPSHOT" data/gb-control-replay
```

To replay coverage offline, download `inputs/source-responses.tar.gz` from the recovered-edition attempt in this worktree's local MLflow. Extract it into an empty directory and set `CAPTURES` to that directory. It contains the dated ECB query receipts, public endpoint diagnostics and two rendered EPEX page captures. Use the saved capture because the exchange's result URLs can show a different delivery day on a later visit.

```sh
pixi run --locked python -m forecasts.evidence.early_british_auction.audit data/gb-coverage-replay "$CAPTURES/rendered" --captured "$CAPTURES"
```

The candidate audit exits with failure after writing `research/coverage.csv` and `research/conclusion.json` to MLflow. The row ledger distinguishes the dates probed directly from dates absent in the recovered inventory. The private `inputs/gb-quarters.csv` records each recovered price, exchange update, source hash, FX date, currency conversion and UTC delivery interval. Omit `--captured` to refresh the HTTP and FX probes against the same supplied exchange tables.
