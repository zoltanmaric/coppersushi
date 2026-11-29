# Does weather ensemble spread improve DE–LU price intervals?

**Selected for retrospective development.** The [approved plan](https://github.com/zoltanmaric/coppersushi/blob/7d5c786e/specs/kpler-wis.html) requests this comparison independently of the four other experiments. Disagreement about tomorrow’s German residual load could identify quarters in which CatBoost should widen its price intervals. The [accepted price model](../../../forecasts/reports/evaluation.json) covered only 60.1% of quarters with its 95% interval (MLflow `4d647013a5414b35ad4fdc8db0175a33`). The [Kpler synthesis](kpler-day-ahead-features.md) motivates preserving coherent weather scenarios. Cost is one source audit and up to three sets of nine monthly fits. Learning a weather-to-MW model is a separate experiment.

## Inputs and comparisons

Use issued German national demand, total wind (including offshore) and solar power in MW driven by the **same weather run and member**. For each physical delivery quarter and member, subtract that member’s wind and solar from its demand. Take the linear median and interquartile range (75th minus 25th percentile) across the full published roster of equiprobable members. Exclude a separate deterministic forecast. Match source, geography, run, member and valid interval before arithmetic. Map an hourly mean MW value to the four physical quarters it covers.

Use one provider and ensemble family throughout. Select by complete eligible coverage before fitting or scoring. Prefer an archived project edition, then a public operational MW archive, then accessible provider instances. Use the latest common complete edition published by the previous day’s 11:00 Berlin cutoff. Preserve the issue, publication evidence, member roster, units, interval bounds, delivery mapping and content hashes outside the price snapshot. Forecast initialization alone cannot establish publication. Marginal percentiles, deterministic TSO curves, weather in physical units and retrospective model reforecasts do not supply these editions.

Audit **all** training, warmup and scoring days (2025-10-15 through 2026-09-30) before a physical-feature fit. An unresolved edition, partial member roster or missing quarter fails each dependent comparison. Record the affected dates, stages and counts. Retain the runnable price control.

1. Refit the registered price/calendar control on the frozen snapshot. Check price and reference predictions against the accepted archive over January–September before reporting the February–September comparison.
2. Add only the member-wise residual-load median to the identical price model.
3. Add the residual-load interquartile range to that median model, holding every edition and training row fixed. Compare to the median-only model to isolate spread, and to prices alone and the seasonal reference for absolute value.

## Decision

Keep the [registered settings](../../../forecasts/run-config.json), monthly expanding fits, issue-time price features and fit-time eligible labels. Use January 2026 as warmup. Score each physical quarter from February 1 through September 30, 2026. Report overall and monthly WIS, mean absolute error of the median, coverage and mean width for both intervals. Use the registered 2,000 paired seven-day moving-block draws for 95% intervals on mean quarter-weighted WIS differences in €/MWh.

Advance a candidate to fresh dates if the upper bound of its candidate-minus-prices interval is below zero. Attribute incremental skill to spread only if its paired upper bound against median-only is also below zero. Report the reference comparison separately. Otherwise retain the control. Missing editions leave the price-skill question unresolved. January–September was previously inspected and cannot confirm a gain.
