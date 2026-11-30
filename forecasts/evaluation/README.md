# Historical evaluation

[Forecasts](../README.md) · [Inputs](../inputs/README.md) · [Model](../model/README.md) · [Tracked execution](../execution/README.md)

[evaluate()](workflow.py) builds point-in-time features, calls [forecast_months()](backtest.py) to fit and predict in expanding monthly windows, then passes fixed predictions and realised prices to [score_forecasts()](scoring.py). The score compares the five-quantile price model and seasonal reference over the same delivery quarters. See the [evaluation contract and result](../../coppersushi-wiki/price-forecasting/evaluation.md) for metrics and interpretation.

## Evaluation policy

The registered backtest measures **retrospective forecast accuracy**. Its `forecast_coverage` of 100% means both methods predicted every registered quarter in the reconstruction. Verifying that a forecast was available to a user by 11:15 Berlin requires the [issued edition and its on-time read receipt](../operations/README.md).

| Decision | Rule |
|---|---|
| Which prices may enter a forecast? | Build each delivery day’s inputs at the preceding day’s 11:00 Berlin cutoff. Apply the frozen snapshot’s timing assumptions to each price version. Historical replay permits documented or assumed availability. The report records those assumptions. [Version selection](../inputs/availability.py) |
| Which model predicts each day? | Fit once per delivery month on earlier delivery dates, using labels eligible at the first forecast’s cutoff. Keep each training example’s own historical input cutoff. Reuse the fit throughout the month and refresh the price inputs each day. [Monthly backtest](backtest.py) |
| What if something is missing? | Stop before publishing a score if a required price input, training label, prediction or realised price is missing. A failed fit or fallback prediction also prevents scoring. An approved source exception belongs in the frozen input record with its dates, quarters and timing evidence. [Input checks](../model/coverage.py) · [Scoring checks](scoring.py) |
| What happens at a clock change? | Evaluate every physical quarter of the Berlin delivery day (92, 96 or 100). A same-clock lag may be missing when that local quarter never occurred on the earlier spring day. Both repeated autumn delivery quarters remain in the score. [Clock-change check](../model/coverage.py) |
| Which prices settle the score? | Freeze predictions first, then join the latest retained realised auction price for the same UTC quarter. Score CatBoost and the seasonal reference on identical quarters. A price recovered later can settle an earlier forecast; using it as an input requires eligibility at that forecast’s own cutoff. [Scoring](scoring.py) |

**November 21 illustrates the distinction.** The [registered source exception](../../coppersushi-wiki/price-forecasting/research/november-price-benchmark.md) supplied 96 prices for scoring November 21 and for later inputs under the snapshot’s timing assumptions. A replay limited to archived inputs would mark November 22 as missed: at the November 21 cutoff, the forecast archive had none of those 96 required prices. Such a replay must retain the missed day in its coverage denominator. The command below runs the retrospective benchmark.

## Run the backtest

```sh
pixi run --locked python -m forecasts.evaluation --snapshot "$BASELINE_SNAPSHOT" --output data/forecasts/evaluations/baseline
```

Locate the snapshot with the [local evaluation command](../README.md#local-model-evaluation). Use a new output directory. `--config` defaults to the [registered run settings](../run-config.json), which specify the required snapshot ID and evaluation period. The command writes `features.parquet`, fitted models, `predictions.parquet`, and `report.json`. Use [tracked execution](../execution/README.md) to retain the run’s environment and register its outputs with MLflow.
