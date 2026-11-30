# Prices published by forecast cutoff

Selected on 2026-11-30 after the [source timing audit](../data-sources.md#prices). Test whether the registered prices-only model beats the seasonal reference on January 1 through November 30, 2026 under published-by-cutoff replay. Use October 1, 2025 for lag history and October 15 for the first training example. Refit on expanding history before each delivery month. Fix the registered features, hyperparameters and metrics. Compare both methods on every physical delivery quarter, with pooled and monthly weighted interval score and median absolute error. Keep the result regardless of which method wins.

Use canonical ENTSO-E and SMARD price versions, with JAO spreads and an eligible ENTSO-E anchor where needed. Accept documented schedule assumptions as recorded in the audit. Apply each training example’s historical forecast cutoff and each month’s fit cutoff to its labels. Use the latest retained canonical truth for scoring. Stop on missing required rows, conflicting prices or fallback. The cost is eleven monthly fits. These dates are retrospective development data.

## Result

Run `6b4e3a23b6704cd1830e4ef7` scored all 32,064 quarters on 334 days. CatBoost’s pooled WIS was 23.32 €/MWh against 21.66 for the seasonal reference. Its median MAE was 31.81 against 33.94 €/MWh. The model’s nominal 95% interval covered 57.6% of prices, compared with 90.6% for the reference. Keep the seasonal reference as the method to beat on WIS. Both methods reproduced their previous January–September pooled WIS. Of the 334 scored dates, 90 relied on scheduled publication for at least one input.

The canonical source files rebuilt the same snapshot bytes. The frozen runtime reproduced predictions and scores from the eleven saved models. MLflow execution `0f772e38b56b429a8eba05f8997bcd40` retains the source bundle, build script, snapshot and scores. The separate December fit used 39,556 training quarters through November 30. It has no December score in this evaluation.
