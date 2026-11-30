# Price forecasting

Start with the [forecasting system design principles](forecasting-system-design.md#principles). For a worked introduction, open [Reading Google’s MLOps guide for power forecasting](../lessons/forecasting-systems/index.html). The [operational cases](price-forecasting/operational-forecasting.md) work through the evidence for the 11:00 DE–LU forecast.

For a live Germany–Luxembourg forecast, the delivery date determines the training run. Read the issued edition’s fit receipt to identify the monthly model and its training inputs. For December 1, 2026, the applicable fit is December’s, with a November 30 cutoff at 11:00 Berlin. [Monthly fit schedule](../forecasts/README.md#aws-operations) · [Edition and fit lookup](../forecasts/operations/README.md#trace-or-retry)

The [registered backtest](price-forecasting/evaluation.md#result) scores each delivery month with a model fitted on earlier months. Its final date is the last day scored.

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
