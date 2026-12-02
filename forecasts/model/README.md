# Price model

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Evaluation](../evaluation/README.md)

The [shared feature operation](features.py) builds quarter-hour features at the requested information cutoffs. It turns eligible DE–LU auction prices into same-clock price lags, daily price summaries, fixed Berlin calendar fields, and flags for missing inputs. [Price lags](price_features.py) average repeat quarters when the clocks change in autumn. A spring lag quarter that did not occur stays empty.

The [training pipeline](../pipelines/training/pipeline.py) fits the CatBoost quantile model and [seasonal reference](reference.py) with price actuals eligible at the training cutoff. The [inference pipeline](../pipelines/inference/pipeline.py) applies the saved model version to the delivery intervals and produces five price quantiles for each method. [Prediction](prediction.py) retains raw model quantile crossings for inspection.

[Fit and issue from the command line](../README.md#on-demand-day-ahead-forecast). See the [evaluation contract](../../coppersushi-wiki/price-forecasting/evaluation.md#defaults) for the completeness checks applied before fit and issuance.
