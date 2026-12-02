# Price model

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Evaluation](../evaluation/README.md)

[build_day_ahead_price_features()](features.py) builds quarter-hour features for the requested delivery dates and information cutoffs for historical fitting and daily issuance. It turns eligible DE–LU auction prices into same-clock price lags, daily price summaries, fixed Berlin calendar fields, and flags for missing inputs. [Price lags](price_features.py) average repeat quarters when the clocks change in autumn. A spring lag quarter that did not occur stays empty.

[train_model()](training.py) fits the CatBoost quantile model and [seasonal reference](reference.py) with labels available at that month’s first issue. [predict_day()](prediction.py) uses the saved fit to produce five price quantiles from each method and records raw model quantile crossings.

[Fit and issue from the command line](../README.md#on-demand-day-ahead-forecast). See the [evaluation contract](../../coppersushi-wiki/price-forecasting/evaluation.md#defaults) for the completeness checks applied before fit and issuance.
