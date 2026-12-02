# Price forecasting

Start with the [forecasting system design principles](forecasting-system-design.md#principles). For a worked introduction, open [Reading Google’s MLOps guide for power forecasting](../lessons/forecasting-systems/index.html). The [operational cases](price-forecasting/operational-forecasting.md) work through the evidence for the 11:00 DE–LU forecast.

The Germany–Luxembourg day-ahead forecast has its own [product package](../forecasts/README.md).

## Design

- [Forecast contract](price-forecasting/germany-luxembourg.md): market, deadline, inputs and outputs.
- [Storage and execution](price-forecasting/forecast-infrastructure.md), including [foundation scope and when to revisit CD and CT](price-forecasting/forecast-infrastructure.md#automation-scope).
- [Data sources](price-forecasting/data-sources.md): verified contracts and availability limits.
- [Evaluation](price-forecasting/evaluation.md): chronological comparisons and scoring.

## Architecture

Read the [forecast stages and connections](../forecasts/web/pipeline.json) directly in the checkout. The viewer renders the historical computation in **How it works**. Its [AWS export](../forecasts/web/README.md#daily-aws-editions) shows the schedule state at export time and each delivery day’s verified edition. [Open the interactive diagram with a saved run](../forecasts/web/README.md).

Scientific contracts and decisions remain in the design pages linked above. The viewer links to their recorded revisions. The [cloud execution record](price-forecasting/forecast-infrastructure.md#cloud-execution) covers AWS fit and issue evidence.

## Research

The [research index](price-forecasting/research/index.md) owns proposals, relationships, status and the recommended next choice. The [baseline review](price-forecasting/research/baseline-review.md) records the retrospective evidence and links to actual MLflow executions. The [baseline result](price-forecasting/evaluation.md#result) records the selected comparison. [Research-record contract](price-forecasting/forecast-infrastructure.md#research-history).

## Model identity

See [Forecast terms and relationships](../forecasts/ONTOLOGY.md#forecast-model-version) for model identifiers, training runs and replay vocabulary.

## Inspecting price features

The forecast project exposes training, inference and backtest as named Kedro pipelines. Its [default backtest graph](../forecasts/pipelines/README.md) runs the full evaluation from the verified snapshot through scoring. The evaluation CLI and the tracked Metaflow runner execute that graph. Each issued row records the identity of its serving fit. Scoring and quarter inspection check that identity against the published bundle, so replacing a fit for the same date cannot silently change the attribution. The inspector reads the saved feature, forecast, score, label and revision datasets from the same catalog as the backtest. Historical SMARD publication timing is assumed.
