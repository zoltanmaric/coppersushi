# Price-history benchmark through November 2026

Selected on November 30 to extend the [registered prices-only comparison](prices-only-baseline.md). The earlier run (MLflow `4d647013a5414b35ad4fdc8db0175a33`) found lower weighted interval score for the seasonal reference. Test whether that ordering persists over the longer window. Defer feature and calibration changes so the benchmark measures the same forecasting methods.

Evaluate January 1–November 30, 2026 inclusive. Start price history on October 1, 2025 and training on October 15. Keep the registered features, model settings, quantiles, scoring and 11:00 Berlin issue cutoff. Fit once per delivery month on expanding prior history. Score both methods on all 32,064 delivery quarters, including both clock changes. Historical price availability follows the snapshot’s recorded assumptions.

Report pooled and monthly weighted interval score, median errors, interval widths and coverage. Check the January–September overlap against the earlier receipt and identify revised prices or predictions if it differs. Promote the complete, independently reproduced run regardless of the winner. Missing required prices, predictions or outcomes prevent promotion. The execution budget covers eleven monthly fits and one reproduction. This is a retrospective development benchmark.

The November 30 SMARD collection lacked exactly the 96 quarters of November 21. Both regional chart feeds and the CSV export confirmed the gap. Before fitting, the owner approved those 96 final Nord Pool German day-ahead prices corroborated by Energy-Charts. Keep the exchange update and actual retrieval time for each recovered row.

A November 30 check of the [forecast resolver](../../../coppersushi/pipelines/market_data/README.md#price-selection) found that the archive’s first November 21 editions arrived on November 28. Neither SMARD nor ENTSO-E supplied a direct DE–LU price in those editions. With the November 28 archive evidence, the resolver reconstructed all 96 prices from other zones and JAO spreads. Each matched the [exchange prices used in the benchmark](../../../forecasts/reports/evaluation.json). At the November 21 11:00 Berlin cutoff for the next forecast, the archive supplied zero eligible quarters. See the [evaluation policy](../../../forecasts/evaluation/README.md#evaluation-policy) for how the runner treats inputs and scoring outcomes.

## Decision

The [pre-fit plan with the approved source exception](https://github.com/zoltanmaric/coppersushi/blob/5c85254ad71b9b00a59dbaf2929d12b21839e0bd/coppersushi-wiki/price-forecasting/research/november-price-benchmark.md) preceded the first fit. The [proposal attached to the audited repeat](https://github.com/zoltanmaric/coppersushi/blob/82229876e89837c387aa0b9bebb7f5d87b6ae237/coppersushi-wiki/price-forecasting/research/november-price-benchmark.md) already included the first result. The repeat verified the archived source evidence and reproduced the same predictions.

Accept the eleven-month comparison as the research benchmark. The seasonal reference retained its WIS advantage on the extended window. All predictions and outcomes in the earlier benchmark matched exactly. MLflow execution `e3bd9d54d2274d15acf87075d6d2d279` retains the models and conclusion. [Scores and limitations](../evaluation.md#result) · [Run receipt](../../../forecasts/reports/evaluation.json)
