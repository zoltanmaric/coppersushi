# Day-ahead price forecasts

Forecast the DE–LU auction price for each quarter of tomorrow’s Berlin delivery day. Each issue contains five price quantiles from the fitted model and five from the seasonal reference. Inputs close at 11:00 Berlin on the preceding day. The live edition must be retrievable by 11:15 Berlin. [Scientific contract](../coppersushi-wiki/price-forecasting/germany-luxembourg.md) · [Recorded result](../coppersushi-wiki/price-forecasting/evaluation.md#result)

[Forecast terms and relationships](ONTOLOGY.md)

## Run a pipeline

From `forecasts/`, list the registered graphs with `pixi run --manifest-path ../pyproject.toml kedro registry list`. The [registry](pipeline_registry.py) maps each public name to its graph.

| Workflow | Read the graph | Result |
|---|---|---|
| Training | [training/pipeline.py](training/pipeline.py) | A published forecast model version |
| Inference | [inference/pipeline.py](inference/pipeline.py) | Day-ahead forecasts linked to their model version |
| Backtest | [backtest/pipeline.py](backtest/pipeline.py) | Point-in-time features, trained model versions, forecasts and scores |
| Backtest from sources | [backtest/from_sources.py](backtest/from_sources.py) | A new verified snapshot bound to a backtest |
| Evaluate saved model versions | [evaluation/pipeline.py](evaluation/pipeline.py) | Forecasts and scores from a saved backtest’s features and model versions |
| Inspect a delivery interval | [evaluation/trace.py](evaluation/trace.py) | One quarter traced to the source revisions and model version used |

```mermaid
flowchart TD
    sources["Declared sources"] -->|Collect and verify| snapshot[("Price snapshot")]
    snapshot --> backtest["Backtest · prepare features and train"]
    backtest --> artifacts[("Features and model versions")]
    artifacts --> evaluate["Evaluation · issue and score forecasts"]
    snapshot -->|Price actuals| evaluate
    evaluate --> report[("Scored forecasts and report")]
    snapshot --> training["Training · fit one model version"]
    training --> version[("Published model version")]
    version --> inference["Inference · forecast a delivery day"]
    snapshot -->|Eligible price history| inference
    click snapshot "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/inputs/README.md"
    click backtest "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/WORKFLOWS.md#backtest-with-a-new-snapshot"
    click evaluate "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/evaluation/README.md"
    click training "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/WORKFLOWS.md#standalone-training-and-inference"
    click inference "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/WORKFLOWS.md#standalone-training-and-inference"
```

[Run training, load a model version for inference, replay a backtest or inspect a delivery interval in Kedro-Viz](WORKFLOWS.md).

## Follow one forecast

| What you want to inspect | Where to start |
|---|---|
| What did AWS issue for each delivery day, and when was it verified? | [Issued forecasts in the Observatory](web/README.md#daily-aws-editions) |
| Which price versions were eligible at the deadline? | [Inputs](inputs/README.md) |
| How do I follow a scored backtest quarter to its features and fitted model? | [Executable backtest in Kedro-Viz](WORKFLOWS.md) |
| Which features enter the monthly fit and the daily prediction? | [Model](model/README.md) |
| Where do price actuals enter, and how are the two methods scored? | [Evaluation](evaluation/README.md) |
| Which inputs, code and models produced this run? How can I reproduce it? | [Execution](execution/README.md) |
| How do I inspect one day and its uncertainty bands in a tracked evaluation? | [Viewer](web/README.md) |

The product root holds the public commands and three shared contracts: [run settings](config.py), [Berlin delivery times](market.py), and [source fingerprints](provenance.py). The [registered settings](run-config.json) and [result receipt](reports/evaluation.json) identify the comparison reproduced by the runner and shown by the viewer.

## AWS operations

Every delivery day in a month uses the same [forecast model version](ONTOLOGY.md#forecast-model-version). Each morning at 11:00 Berlin time, the daily job loads the model version for tomorrow’s delivery month and uses the latest eligible price history to produce five estimates per quarter-hour for each method.

On November 29, the daily job uses the November model version for November 30. On November 30 at 11:00, both jobs start. Training builds the December model version using inputs eligible at the cutoff. The daily job waits for that version, then forecasts December 1. If the forecast and its validated read receipt are unavailable when the clock reaches 11:15, December 1 is a missed issue.

EventBridge Scheduler starts three Berlin-time executions. Metaflow defines the Step Functions workflows, and AWS Batch runs their steps on Fargate.

```mermaid
flowchart TB
    inputs["Pinned snapshot + market archive"] --> fit["Monthly model training"]
    fit -->|Bundle and month pointer| models[("Model versions · S3")]
    subgraph daily["Daily issue workflow"]
        issue["Issue for delivery date · inference pipeline"] -->|On success| witness["Witness · separate reader role"]
    end
    models -->|Delivery month’s bundle| issue
    archive["Eligible archive prices"] --> issue
    issue -->|Write edition| editions[("Dated editions · S3")]
    editions -->|Read back and validate| witness
    witness -->|Write first-read receipt| receipts[("Receipts · S3")]
    deadline["Separate deadline schedule"] -->|Start check-only execution| check["Overdue check"]
    check -->|Read expected day| reader["Forecast reader"]
    caller["Researcher"] -->|Request delivery date| reader
    editions --> reader
    receipts --> reader
    models --> reader
    fit -->|Register verified fit| review
    review -->|Resolve approved model| issue
    reader -->|Optional verified daily editions and first-read times| exporter["Observatory exporter"]
    scheduler["EventBridge Scheduler"] -->|Optional schedule state and workflow version| exporter
    savedRun[("Saved backtest run · local")] -->|Verified results and run source revision| exporter
    review[("SageMaker MLflow App")] -->|Latest review for the saved run| exporter
    registry["Named forecast pipelines · Kedro"] -->|Graph topology matched to saved run revision| exporter
    exporter -->|Write offline pages, graphs and data| files["Export directory"]
    files -->|Open in browser| viewer["Forecast Observatory"]
    click fit "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/operations/README.md"
    click reader "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/operations/README.md"
    click deadline "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/infra/aws/README.md"
```

- **Daily issue.** The producer writes the edition. Its next workflow step reads the edition back using the witness role and records when it first passed validation. The authenticated reader returns a live forecast only after it verifies the fit, edition and matching on-time receipt.
- **Missed issue.** Even if the producer never starts, the deadline schedule starts a separate execution of the daily workflow in check-only mode. It calls the same reader. A missing or late artifact fails the check and leaves a dated attempt for the operator. If Scheduler cannot start the check itself, inspect its dead-letter queue.

[Retrieve, trace and retry a forecast](operations/README.md) · [AWS infrastructure](infra/aws/README.md)

## On-demand day-ahead forecast

From the repository root, use the [locked Pixi environment](../README.md#local-installation). The November fit needs a verified training snapshot covering the October 2025 warmup through October 31, 2026. Fit once for that delivery month. Set `DELIVERY_DATE` to the Berlin delivery day and use that month’s fit. Use a new output path for each edition. Give the issue and reader commands the same 11:15 Berlin deadline on the preceding day. The 11:00 information cutoff still governs input selection.

```sh
pixi run --locked python -m forecasts.monthly_fit --fit-day 2026-11-01 --snapshot "$TRAINING_SNAPSHOT" --output "$MONTHLY_FIT"
: "${DELIVERY_DATE:?Set the Berlin delivery date in YYYY-MM-DD format}"
PUBLICATION_DEADLINE=$(pixi run --locked python -c '
from datetime import date, timedelta
import sys
from forecasts.market import cutoff
print((cutoff(date.fromisoformat(sys.argv[1])) + timedelta(minutes=15)).isoformat())
' "$DELIVERY_DATE")
EDITION="forecast-${DELIVERY_DATE}.json"
pixi run --locked python -m forecasts.daily --delivery-date "$DELIVERY_DATE" --archive-bucket "$COPPERSUSHI_CACHE_BUCKET" --run "$MONTHLY_FIT" --output "$EDITION" --publication-deadline "$PUBLICATION_DEADLINE"
pixi run --locked python -m forecasts.daily --read "$EDITION" --publication-deadline "$PUBLICATION_DEADLINE"
```

[Monthly fitting](monthly_fit.py) publishes the bundle. [Daily issuance](daily.py) checks its identity, selects free-source prices visible at issue time and records each price's evidence in the edition. A required price missing before the deadline makes the attempt retryable and reports all affected quarters. A late attempt records a missed edition and exits with status 1. Conflicting archive prices stop the attempt immediately and record a missed edition with the conflicting receipts. After investigating the receipts, use a fresh output path for any manual rerun. The read command validates a live issued edition before recording the first successful read in the adjacent `.availability.json` file.
Use a local filesystem that updates the surviving inode's change time when a hard link is removed and supports atomic rename. Keep published editions in place with their file metadata intact. The reader can accept a live edition once the staging name is removed. The inode change time must precede the deadline. The edition's `issued_at` records the publisher's time before the final filesystem operations.

Use `--replay` with the market archive to reconstruct the prices available at the 11:00 cutoff. Use `--replay --snapshot PATH` for historical reconstruction under a frozen snapshot's recorded timing assumptions. The output records reconstruction mode even when required prices are missing. Evaluation uses its pinned snapshot.

### Monthly training from the market archive

Use the November prices-only bundle `ef683f971ef0b733b5f7ad0b` for the frozen configuration and snapshot identity. Audit each feature at its historical issue deadline and the reference history and labels at the fit cutoff. Use a fresh coverage directory for each attempt.

```sh
pixi run --locked python -m forecasts.monthly_fit --fit-day 2026-12-01 --config "$NOVEMBER_FIT/config.json" --snapshot "$TRAINING_SNAPSHOT" --archive-bucket "$COPPERSUSHI_CACHE_BUCKET" --coverage-output "$COVERAGE_DIR" --audit-only
```

`coverage.json` reports counts. `selections.parquet` identifies each interval, cutoff, source, receipt or snapshot row version, and any gap. For a price conflict, the report identifies the affected quarter and its competing receipts. For a rejected frozen version, it records the timing evidence and reason. An unreadable receipt identifies the affected source day and cutoff. Any unresolved quarter fails the audit. Once the fit cutoff has passed and the frozen-row and daily-issuance comparisons pass, replace `--audit-only` with `--output "$MONTHLY_FIT"` and choose a fresh `--coverage-output`. The fit saves its audited selections in the bundle.

## Local model evaluation

```sh
pixi run --locked python -m forecasts.evaluation --snapshot "$BASELINE_SNAPSHOT" --output "$NEW_EVALUATION_DIRECTORY"
```

Use the immutable snapshot named in [run-config.json](run-config.json) for the registered evaluation. Read the [evaluation workflow](evaluation/README.md) to follow the registered nine monthly folds. Use [tracked execution](execution/README.md) to retain a reproducible run.

## Forecasts

[Open a saved run in the viewer](web/README.md). Its **How it works** view explains the computation. [Source evidence](evidence/README.md) and [research decisions](../coppersushi-wiki/price-forecasting/research/index.md) document the basis for comparisons.

## Development

```sh
pixi run --locked test-forecast
pixi run --locked typecheck
pixi run --locked component-imports
```

The [archive audit](source_audit/README.md) checks the retained price, weather and demand sources. Its recorded-year test needs `FORECAST_BASELINE_SNAPSHOT` set to the verified historical snapshot directory. [Infrastructure](infra/README.md) owns private S3 storage.
