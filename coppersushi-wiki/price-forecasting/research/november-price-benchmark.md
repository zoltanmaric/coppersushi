# Price-history benchmark through November 2026

Selected on November 30 to extend the [registered prices-only comparison](prices-only-baseline.md). The earlier run (MLflow `4d647013a5414b35ad4fdc8db0175a33`) found lower weighted interval score for the seasonal reference. Test whether that ordering persists over the longer window. Defer feature and calibration changes so the benchmark measures the same forecasting methods.

Evaluate January 1–November 30, 2026 inclusive. Start price history on October 1, 2025 and training on October 15. Keep the registered features, model settings, quantiles, scoring and 11:00 Berlin issue cutoff. Fit once per delivery month on expanding prior history. Score both methods on all 32,064 delivery quarters, including both clock changes. Historical price availability follows the snapshot’s recorded assumptions.

Report pooled and monthly weighted interval score, median errors, interval widths and coverage. Check the January–September overlap against the earlier receipt and identify revised prices or predictions if it differs. Promote the complete, independently reproduced run regardless of the winner. Missing required prices, predictions or outcomes prevent promotion. The execution budget covers eleven monthly fits and one reproduction. This is a retrospective development benchmark.
