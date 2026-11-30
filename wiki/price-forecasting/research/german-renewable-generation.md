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

## Outcome

All six physical-feature arms failed the input audit before fitting. Wind-only and solar-only each failed on their own required source. Each of the 33,792 quarters from October 14, 2025 through September 30, 2026 lacked a qualifying wind and solar edition in the retained monthly files. October 14 supplies the first lag. A [signed-in revision audit](../data-sources.md#renewable-generation) also found no eligible German country or 50Hertz edition for the sampled wind and solar quarters on the first training day. This blocks both national input routes. The demand history independently lacked a complete eligible curve on 50 of 351 target dates. The lagged arm also lacks verified prior-day demand for 51 targets, including the October 14 seed. Either demand requirement fails on 63 distinct target dates. Price skill for these six arms remains unresolved. Reopen the comparison when a complete issue-time archive is available.

Across 23,228 development quarters, the verified price control scored 21.597 €/MWh against 20.012 for the seasonal reference. CatBoost minus reference was +1.585 €/MWh (paired 95% interval +0.024 to +3.441). The seasonal reference remains the stronger interval forecast on these dates. [Monthly scores, errors, coverage and widths](../../../forecasts/evidence/german-renewables/control.csv) · [MLflow execution IDs and disposition](../../../forecasts/evidence/german-renewables/execution.json)
