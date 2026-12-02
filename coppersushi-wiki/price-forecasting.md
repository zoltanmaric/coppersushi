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

See [forecast terms and relationships](../forecasts/ONTOLOGY.md#forecast-model-version) for the training run, the selected prediction method and the saved model version. The [training and inference workflows](../forecasts/WORKFLOWS.md) publish and consume that version.

## Inspecting price features

The [executable Kedro replay](../forecasts/kedro/README.md) runs archive preparation, feature construction, training and prediction. Training and inference consume the same point-in-time feature table. Expand the feature operation to follow a quarter’s information cutoff and SMARD revision into its lag value, then match the forecast’s fit ID to the published bundle. The September 30, 2026 run produced 30,912 feature rows, 30,816 labeled training rows and 96 forecast quarters. A fresh inference process using the saved fit reproduced all 96 rows. Historical publication timing is assumed.
