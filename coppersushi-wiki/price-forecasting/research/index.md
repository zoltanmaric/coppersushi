# Forecast research

## Experiments and decisions

- [Price-history baseline](prices-only-baseline.md) — The frozen plan tests CatBoost with price history and the Berlin calendar against a seasonal reference. It fixes monthly refits, the 11:00 cutoff and when missing data must stop the run.
- [Scores and replay](../evaluation.md#result) — Across 273 days, median error improved but the nominal 95% band covered only 60.1% of quarters. The seasonal reference won on [weighted interval score](../evaluation.md#wis). Replay reproduced all 26,204 predictions.
- [Earlier three-model review](baseline-review.md) — Reviewers found narrow intervals and opposite midday and evening biases. The retrospective review separates those observations from possible causes and lists [original MLflow runs and recovery evidence](baseline-review.md#execution-history).
- [Invalid October–November 2026 replay](autumn-replay.md) — Collection omitted demand. All 54 days used the weather fallback, and two days lacked outcomes. The note identifies which training windows and forecasts a full-input rerun must replace.
- [Research records](../forecast-infrastructure.md#research-history) — Where to find a proposal, the decision to run it and the resulting evidence. Explains how wiki records relate to MLflow executions and their retained artifacts.

## Methods from other forecasters

- [Kpler day-ahead features](kpler-day-ahead-features.md) — Ranks eight experiments for Germany–Luxembourg. The first uses archived forecasts and observed prices to test whether median errors by quarter within each hour recur in a later development period.
- [Electricity Maps forecasting](electricity-maps-forecasting.md) — Traces weather through grid forecasts to German prices using 26 forecasts from 12 zones. Identifies which inputs could reach an 11:00 issue and how auction and battery comparisons differ.
- [GridCast releases](electricity-maps-gridcast-sources.md) — Compares reported gains by model version, market, lead time and reference. Tracks changes to weather arrival and market inputs, including where missing test dates limit comparisons.
- [Electricity Maps engine and benchmarks](electricity-maps-forecast-engine-sources.md) — Follows the move from local carbon signals to a forecast grid. Separates engineering talks from battery tests and identifies the evidence available for each claim.

## Candidates

All six proposals remain unselected and untested. The baseline review informs these choices. Its January–September 2026 dates count as development evidence.

| Proposal | Question and dependencies | Estimated cost |
|---|---|---|
| [Training versus future diagnostics](training-future-diagnostics.md) · Recommended first | Where do coverage and bias change by hour, month and fit? Audit inputs first. The patterns could guide model, calibration and viewer choices. | Low to medium · predict with saved models |
| [Simpler model](simpler-model.md) | Does reducing one complexity setting improve future errors and coverage despite a worse training fit? Choose the setting after diagnostics and hold inputs fixed. | Medium · repeat monthly fits |
| [Interval calibration](interval-calibration.md) | Can earlier forecast errors improve coverage without excessive width or score penalties? Keep the model fixed and check that later outcomes cannot affect earlier corrections. | Medium · chronological replay and leakage tests |
| [Incremental input value](incremental-input-value.md) | What does weather add to prices, and demand to weather? Compare saved predictions on matching quarters and resample whole days, separating periods with and without demand. | Low · no refitting |
| [Prospective validation](prospective-validation.md) | Which inputs actually arrive by 11:00 Berlin time? Save editions, misses and forecasts before joining outcomes. Requires a deployment decision, a budget and fixed success criteria. | High · daily operation over a new period |
| [Viewer diagnostics](viewer-diagnostics.md) | Can readers trace hourly and monthly bias to daily curves while keeping training fit distinct from forecast skill? Requires an export schema and reviewed design. | Medium · exporter and viewer changes |
