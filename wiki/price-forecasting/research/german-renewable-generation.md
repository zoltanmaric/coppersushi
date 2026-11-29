# German renewable generation and residual load

## Selection

The approved [five-experiment design](https://github.com/zoltanmaric/coppersushi/blob/7d5c786e/specs/kpler-wis.html) selects issued generation forecasts in MW to test whether physically comparable supply changes explain DE–LU price uncertainty. Wind should help across the day and solar particularly around midday. Demand net of these two sources may add information about the marginal generator. This is the generation experiment from the [Kpler synthesis](kpler-day-ahead-features.md). The other four experiments have independent controls. A weather-to-generation model is outside this selection. Cost is one edition audit and up to six sets of monthly fits.

## Frozen comparisons

Each row adds features to the same prices/calendar CatBoost. Register and audit each row independently.

| Arm | Additional MW features | Primary comparator |
|---|---|---|
| Wind | German wind (onshore plus offshore) | Prices |
| Solar | German solar | Prices |
| Wind and solar | Wind and solar as separate features | Prices, wind, solar |
| Components | Wind, solar and German demand | Wind and solar |
| Residual load | Components and demand minus wind minus solar | Components |
| Lagged residual load | Residual-load arm and its prior delivery day's same-clock residual-load forecast | Residual-load arm, components |

Use Germany country, or the sum of its four non-overlapping control areas with complete coverage. Require evidence for geographic equivalence before accepting another area. Screen provider editions for delivery, unit, coverage and availability at 11:00 Europe/Berlin on the preceding day. Select the latest eligible edition of the registered product. Screen retained ENTSO-E updates under the [historical timing contract](../data-sources.md#point-in-time). Earlier visible editions can recover later updates. A different provider must supply a consistently defined series and historical issuance evidence for the window. Never splice unrelated forecasts. For the lag, use the prior day's frozen forecast as it stood at its own deadline, starting October 14, 2025. Apply the baseline same-clock DST convention. Archive source responses, retrieval times, per-quarter selection or failure and dates separately from the price snapshot. A missing required nonstructural quarter in training or evaluation fails that arm before fitting. No missing indicators, restricted grid or realised-generation substitutes.

Use the [accepted run](../../../forecasts/reports/evaluation.json), MLflow `4d647013a5414b35ad4fdc8db0175a33`, its frozen snapshot, feature order, seed, as-of labels, configuration and seasonal reference. Start training October 15, 2025. January 2026 is warmup. Score all Berlin delivery quarters February 1 through September 30, 2026 with monthly expanding refits. Verify the prices and reference forecasts against the archive before scoring. Report pooled and monthly WIS, median-price MAE, interval coverages and widths. Report the paired mean WIS difference in €/MWh with the registered 2,000 seven-day block draws and seed. Compare each runnable arm with prices and the reference as well as its primary comparators on identical quarters. Advance to fresh dates only if the upper 95% bound against prices is below zero. Report separately whether it beats the reference. These dates are development data. An edition failure leaves forecast skill unresolved.
