# Forecast terms and relationships

## Delivery day

One market-local calendar day for which prices are forecast. In DE–LU its boundaries are Berlin midnights. A clock change can shorten or lengthen the day. [DE–LU forecast contract](../coppersushi-wiki/price-forecasting/germany-luxembourg.md#contract)

## Delivery interval

One period of electricity delivery with a market price. A delivery day contains many intervals. The current forecast uses quarter-hours and identifies each interval by its UTC start, including when a local clock time occurs twice.

## Delivery day feature request

The information cutoff and coverage requirements for building features for one delivery day. Expanding one request produces one row per delivery interval. [Feature definitions](model/features.py)

## Price actual

The observed auction price for one delivery interval. A source may revise it. Training pairs an interval’s features with the price revision eligible at the training cutoff. Evaluation pairs the saved forecast with the latest revision in the evaluation snapshot. That pair is the input to scoring. [Price sources and revision policy](../coppersushi-wiki/price-forecasting/data-sources.md)

## Backtest window

A training window paired with a forecast period. Each includes its start date and excludes its end date. The forecast period can start after training ends, for example when evaluation begins mid-month. Each month uses an expanding training history and covers the delivery days in that month within the evaluation period. The dataset name is `backtest_windows`. [Training windows](model/window.py)

## Training run

One execution of the training workflow. The run produces a forecast model version. A replay can load the same version from saved artifacts.

## Forecast model version

The saved price models and calibrated seasonal reference for one training window. The `model_version_id` begins with the first scheduled delivery date, followed by `de-lu-day-ahead` and a fingerprint suffix. The full fingerprint covers the saved files and training evidence. Replay retains the same ID. The publication record carries a separate UTC `published_at` timestamp so two publications for the same delivery month can be ordered. Training publishes model versions. A standalone evaluation reads the saved versions once and pins them for forecasting and scoring. Older forecasts used `fit_id`. [Version fingerprint](training/fit_records.py)

## Training pipeline and configuration

The versioned training steps and effective settings that define how to fit the forecast model. A routine refit runs the approved pipeline and configuration at a later cutoff and creates a new forecast model version.

## Registered model

The named collection in MLflow, `de-lu-day-ahead` for live issuance. Registering a fit adds a numbered model version and links it to the forecast fit fingerprint through its pinned fit record. The registry number identifies the registration. The forecast's `model_version_id` identifies the saved fit.

## Candidate and approved model

A candidate is a registered version under release validation. Promotion records the validation evidence and assigns MLflow's `champion` alias to the approved version. Rollback moves the alias to a previously approved version eligible for the delivery date. Each issued forecast retains its original numbered selection. [Forecast operations](operations/README.md)

## Selected model

The prediction method that supplied the forecast in a particular row. The `selected_model` field identifies the method. The model version identifies the saved artifacts used for that forecast. [Forecast row](inference/prediction.py)

## Forecast trace

The saved evidence for one interval’s forecast, including the input price revisions, feature values, model version and training window, forecast quantiles, and price actual used for scoring. The operation is `inspect_delivery_interval` and its result is a `forecast_trace`. [Inspection implementation](evaluation/trace.py)

## Model evaluation

Measuring the forecast quality of specified model versions over specified delivery dates. The [evaluator](evaluation/pipeline.py) issues forecasts from their saved day-ahead features and compares them with price actuals from the verified snapshot.

## Replay

Reproducing a recorded run and comparing its predictions and scores with the saved result. Evaluating a saved model over a new period answers a different question. [Tracked reproduction](execution/README.md)

## Backtest

Simulate a forecasting policy over historical decision dates. The [backtest](backtest/pipeline.py) builds features using the information eligible at each cutoff, trains each scheduled model version and hands the versions and features to model evaluation.
