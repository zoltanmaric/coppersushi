# Does weather ensemble spread improve DE–LU price intervals?

**Missing member editions.** Both weather comparisons failed before fitting. The [source audit](../../../forecasts/evidence/weather-ensemble-spread/source-audit.md) identifies the archive and timing evidence needed to reopen them.

**Frozen proposal.** The [approved plan](https://github.com/zoltanmaric/coppersushi/blob/7d5c786e/specs/kpler-wis.html) requests this comparison independently of the four other experiments. Disagreement about tomorrow’s German residual load could identify quarters in which CatBoost should widen its price intervals. The [accepted price model](../../../forecasts/reports/evaluation.json) covered only 60.1% of quarters with its 95% interval (MLflow `4d647013a5414b35ad4fdc8db0175a33`). The [Kpler synthesis](kpler-day-ahead-features.md) motivates preserving coherent weather scenarios. Cost is one source audit and up to three sets of nine monthly fits. Learning a weather-to-MW model is a separate experiment.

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

## Execution and decision

The input audit recovered zero complete joint editions across 351 delivery days, including 7,492 initial training quarters, 2,976 January warmup quarters and 23,228 scoring quarters. Both the median-only and median-plus-spread fits stopped at the same prerequisite. Their WIS and paired differences are unknown. The failed MLflow execution is `395ccc570e9b45b9ad2fb9763e45aefe`. [Coverage and affected dates](../../../forecasts/evidence/weather-ensemble-spread/member-coverage.json)

The independent price control refitted all nine months. All ten published quantiles and the scoring truth matched the accepted archive on all 26,204 quarters. Across the 242 February–September delivery days, CatBoost scored **21.60 €/MWh** and the seasonal reference **20.01 €/MWh**. The paired CatBoost-minus-reference difference was **+1.58 €/MWh** (95% seven-day block interval **+0.02 to +3.44**). Historical price publication timing remains assumed. Retain the seasonal reference and leave the weather hypothesis open pending a complete issue-time member archive. [Monthly scores, interval diagnostics and MLflow run ID](../../../forecasts/evidence/weather-ensemble-spread/price-control.json)

### Reproduction

The two original MLflow runs and fitted bundle are preserved in the local study store at `$HOME/.local/share/coppersushi/forecast-research/weather-ensemble-spread`. Set `FORECAST_DATA_ROOT` to that directory to inspect them with the [tracking tools](../../../forecasts/execution/README.md). Use a separate store for verification runs.

From a clean checkout, point `BASELINE_SNAPSHOT` at the registered snapshot and `ACCEPTED_RUN` at the saved forecast run `df111a196c10416aa61d2a15`. The control reads the proposal from its original Git commit. The conditional fetch below recovers it in a shallow clone or after a squash merge. The inventory command reports the physical tables and the Berlin delivery grid used by the audit.

```sh
proposal=0a18178c829eea487a8eafa76a1dcb1367d90ed9
git cat-file -e "$proposal^{commit}" 2>/dev/null || git fetch --no-tags --depth=1 origin "$proposal"
pixi run --locked --environment runtime python -m scripts.weather_ensemble_spread.price_control --snapshot "$BASELINE_SNAPSHOT" --accepted-run "$ACCEPTED_RUN"
pixi run --locked --environment runtime python -m scripts.weather_ensemble_spread.snapshot_inventory --snapshot "$BASELINE_SNAPSHOT"
```
