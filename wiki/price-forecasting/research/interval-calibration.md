# Rolling calibration of DE–LU price intervals

Selected on 2026-11-30 under the [approved five-comparison plan](https://github.com/zoltanmaric/coppersushi/blob/7d5c786e/specs/kpler-wis.html). The accepted monthly CatBoost forecast improved median error while its 95% interval covered 60.1% of quarters. Wider bounds learned from recent out-of-sample errors may lower [weighted interval score (WIS)](../evaluation.md#wis) without changing the median. [Accepted run and settings](../../../forecasts/reports/evaluation.json) · [Kpler motivation and other candidates](kpler-day-ahead-features.md).

## Frozen comparison

Use the accepted prices/calendar execution `df111a196c10416aa61d2a15` (MLflow `4d647013a5414b35ad4fdc8db0175a33`), the frozen price snapshot and its [registered settings](../../../forecasts/run-config.json). Check the saved control replay against every archived quarter and quantile of CatBoost and the seasonal reference. Cost is one chronological pass through saved forecasts. The four physical-input experiments have independent decisions. The earlier [diagnostic proposal](training-future-diagnostics.md) can still inform median improvements.

For each February 1–September 30, 2026 Berlin delivery day, use the previous 28 local delivery days of unadjusted out-of-sample forecasts. January supplies warmup only. Select each historical price version as of the new forecast's preceding-day 11:00 Berlin cutoff under the [price timing contract](../data-sources.md#prices). The previous delivery day's auction has already cleared at this cutoff under the snapshot assumption. Require eligible labels and all physical quarters throughout each window, including the March clock change. A gap fails the comparison and identifies its date.

For each nonmedian quantile q, take the linear empirical q-quantile of eligible price minus the original ordered CatBoost q, pooling all quarters in the window. Add the offset to the target day's q. Hold q50 fixed, clamp q25 and q75 to their respective sides of q50, then extend q2.5 and q97.5 outward just enough to nest both bands. No tuning across windows or hours.

Score all three methods on identical quarters. Report pooled and monthly WIS, median forecast mean absolute error, 50% and 95% coverage and mean widths. Compute paired candidate-minus-control and candidate-minus-seasonal WIS differences with 2,000 moving seven-day block replicates, seed 20261009. Advance to confirmation on fresh dates if the upper 95% bound against CatBoost is below zero. Otherwise keep the unadjusted control for that decision. Report separately whether the interval against the seasonal reference excludes zero. These previously inspected dates are development evidence. The source timing assumption limits claims about live use.

## Result

**Advance to fresh-date confirmation.** Across 23,228 quarters on 242 delivery days, calibrated WIS was 18.48 €/MWh, against 21.60 for CatBoost and 20.01 for the seasonal reference. The paired difference was −3.12 [−4.32, −2.04] against CatBoost and −1.53 [−2.84, −0.11] against the reference (95% seven-day block intervals). Calibration beat CatBoost in all eight months. It lost to the seasonal reference in February and April. [Full monthly results](../../../forecasts/evidence/rolling_calibration/report.json).

The CatBoost median stayed identical on every quarter (mean absolute error 29.57 €/MWh). Its 95% coverage rose from 61.3% to 92.1% as mean width rose from 74.54 to 163.40 €/MWh. The 50% band covered 46.8%, up from 24.1%. These scores support testing the frozen correction on later dates with witnessed label availability. Historical SMARD publication timing is assumed. The experiment does not establish on-time live performance.

MLflow execution `2f0eeafc39e34e1d8078139a926b9016` contains the frozen proposal, control manifest and verification, snapshot manifest, each day's offsets, quarter-level predictions and conclusion. [Replay command](../../../forecasts/evidence/README.md#rolling-interval-calibration) · [Proposal before scoring](https://github.com/zoltanmaric/coppersushi/blob/9acb8bd07a50128cc8d7e161967066e77f66d8e5/wiki/price-forecasting/research/interval-calibration.md).
