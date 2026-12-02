# Forecast terms and relationships

## Delivery day

One market-local calendar day for which prices are forecast. In DE–LU its boundaries are Berlin midnights. A clock change can shorten or lengthen the day. [DE–LU forecast contract](../coppersushi-wiki/price-forecasting/germany-luxembourg.md#contract)

## Delivery interval

One period of electricity delivery with a market price. A delivery day contains many intervals. The current forecast uses quarter-hours and identifies each interval by its UTC start, including when a local clock time occurs twice.

## Delivery day feature request

The information cutoff and coverage requirements for building features for one delivery day. Expanding one request produces one row per delivery interval. [Feature definitions](model/features.py)

## Price actual

The observed auction price for one delivery interval. A source may revise it. Training pairs an interval’s features with the price revision eligible at the training cutoff. Evaluation pairs the saved forecast with the latest revision in the evaluation snapshot. That pair is the input to scoring. [Price sources and revision policy](../coppersushi-wiki/price-forecasting/data-sources.md)

## Training run

One execution of the training workflow. The run produces a forecast model version. A replay can load the same version from saved artifacts.

## Forecast model version

The saved price models and calibrated seasonal reference for one training window. The `model_version_id` begins with the first scheduled delivery date, followed by `de-lu-day-ahead` and a fingerprint suffix. The full fingerprint covers the saved files and training evidence. Replay retains the same ID. The publication record carries a separate UTC `published_at` timestamp so two publications for the same delivery month can be ordered. Training publishes model versions. Older forecasts used `fit_id`. [Version fingerprint](model/version.py)

## Selected model

The prediction method that supplied the forecast in a particular row. The `selected_model` field identifies the method. The model version identifies the saved artifacts used for that forecast. [Forecast row](inference/prediction.py)

## Model evaluation

Measuring the forecast quality of specified model versions over specified delivery dates. The [evaluator](evaluation/pipeline.py) issues forecasts from their saved day-ahead features and compares them with price actuals from the verified snapshot.

## Replay

Reproducing a recorded run and comparing its predictions and scores with the saved result. Evaluating a saved model over a new period answers a different question. [Tracked reproduction](execution/README.md)

## Forecast trace

The saved evidence for one interval’s forecast, including the input price revisions, feature values, model version and training window, forecast quantiles, and price actual used for scoring. The operation is `inspect_delivery_interval` and its result is a `forecast_trace`. [Inspection implementation](evaluation/trace.py)
