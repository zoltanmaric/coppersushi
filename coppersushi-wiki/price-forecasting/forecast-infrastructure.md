# Forecast storage and execution

The [forecast contract](germany-luxembourg.md) defines the market and deadline. The [product overview](../price-forecasting.md) links to the implemented workflow.

## Promise

A researcher should be able to reproduce an issued forecast with one command. The edition must identify its saved fit and the market inputs it used.

Every forecast uses only information available by its issue deadline. Historical evaluation follows the same rule; unverified availability is recorded as an assumption. Reproducing a result does not prove that it was free of future information. The [point-in-time contract](data-sources.md#point-in-time) defines eligibility.

### Selection-principle

Replaying an issued forecast uses its saved fit and input editions. Reconstructing at the deadline can select a correction that arrived after issuance. The [daily issue command](../../forecasts/README.md#on-demand-day-ahead-forecast) records the mode, selected cutoff, fit identity and price evidence. An issued forecast's first successful validated read has a separate timestamp. A missed edition retains whether the attempt was live or a reconstruction.

Choose storage from the reads and writes the system needs. Add complexity only for a demonstrated requirement.

For a single S3 object, a successful PUT makes the complete object available to subsequent authorized GET and LIST requests. A publisher reading it back witnesses access through the publisher’s credentials. To establish which inputs an issued forecast actually used, retain the edition identifiers from that forecast run. [Amazon S3 consistency model](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html#ConsistencyModel) · [Google Cloud MLOps metadata management](https://docs.cloud.google.com/architecture/mlops-continuous-delivery-and-automation-pipelines-in-machine-learning#metadata_management)

## Automation-scope

Research evaluation and reproduction run locally. Monthly fitting and daily issuance also run in AWS using the same scientific commands. The [forecast runbook](../../forecasts/README.md) documents both entry points. The [evaluation receipt](../../forecasts/reports/evaluation.json) records the historical comparison.

## First-stage

Researchers collect frozen training snapshots locally and store them in S3. For retrospective evaluation, Metaflow runs locally and MLflow stores models and reports locally. S3 is the only cloud service this workflow requires.

The shared market archive has a separate, opt-in collection schedule. EventBridge Scheduler invokes one Lambda per publisher to preserve responses and validated editions in private S3. See the [market archive rollout runbook](../../coppersushi/infra/lambda/README.md#market-archive-collection).

| Technology | Responsibility |
|---|---|
| S3 and Parquet | Original downloads and fixed, typed input tables |
| Metaflow | Local workflow execution, intermediate artifacts and run history |
| MLflow | Parameters, scores, predictions, reports and trained models; link back to the Metaflow run |

Metaflow's local metadata and artifacts stay on disk. Configure MLflow explicitly with a local SQLite tracking store and local artifact directory. These local records need preservation to reproduce a run; S3 input storage alone does not back them up. SQLite is internal experiment bookkeeping, not the input database. Keep generated files ignored by Git.

## Inputs

Retrospective evaluation uses its frozen snapshot. Monthly fitting supports either a frozen snapshot alone or archive editions with historical snapshot coverage. Live issuance selects recent prices from the [market data archive](../../coppersushi/pipelines/market_data/README.md) using the forecast's free-source policy. Its edition pins the price evidence and timestamps. The researcher read records first observed availability separately. The fixed historical snapshot also preserves weather and demand for independent investigations. [Daily issue and read](../../forecasts/README.md#on-demand-day-ahead-forecast)

Use a small, explicit S3 layout:

```text
raw/<source>/<fetch-id>/...          original responses and retrieval metadata
snapshots/<snapshot-id>/prices.parquet
snapshots/<snapshot-id>/weather.parquet
snapshots/<snapshot-id>/demand.parquet
snapshots/<snapshot-id>/manifest.json
```

### Snapshot

A snapshot is a fixed set of input files. Write new object keys for each snapshot and never overwrite a published one. Write its manifest last, after validation and upload. Readers require that manifest; an interrupted upload is not a usable snapshot. The manifest records schema version, exact file keys and checksums, row counts, time coverage and links to raw retrieval records. Training receives an explicit snapshot identifier, never a changing `latest` folder.

The [Pandera models](../../forecasts/inputs/schemas.py) define field types, nullability, units and row keys. They generate the Arrow storage schemas and manifest descriptions. A [frozen v1 fixture](../../forecasts/inputs/tests/test_schemas.py) checks compatibility. Preserve the timestamps, revisions and evidence required by the [point-in-time contract](data-sources.md#point-in-time); apply that contract when constructing features.

One file per dataset per snapshot is the starting layout. At the initial data volume, prefer this to daily partitions and compaction jobs. Measure bytes and cold-load time before changing it. Snapshot and archive readers apply their own evidence rules, then supply eligible prices to the same feature functions. The training migration permits a pinned snapshot under its recorded timing assumptions when no eligible archive edition exists. Conflicting editions and failed archive reads stop selection. Feature prices use each historical issue cutoff. Labels and reference calibration use the monthly fit cutoff, with earlier fallback medians selected at their historical issue cutoffs. [Reference calibration](../../forecasts/model/reference.py) · [Archive selection](../../coppersushi/pipelines/market_data/README.md#price-selection)

The three dataset names, checked schemas and snapshot manifests provide the initial inventory. Metaflow and MLflow record the snapshot identifier. A separate catalog, input database, feature store and cache service are deferred until a concrete access or discovery need appears.

### Edition replay

Delta Lake supports reading a table at a retained version or timestamp. Historical feature joins in Feast search backwards from each example’s timestamp. For market editions these operations depend on knowing when the validated input became readable. A publisher’s update time can precede that event. The source policy and the delivery interval still determine which committed price observations the consumer may use. [Delta Lake, historical snapshots and retention](https://docs.delta.io/delta-batch/#query-an-older-snapshot-of-a-table-time-travel) · [Feast, point-in-time joins](https://docs.feast.dev/getting-started/concepts/point-in-time-joins) · [Market edition replay example](https://github.com/zoltanmaric/coppersushi/pull/337)

For an archive read directly through S3, an object-created notification carries the object key and the time S3 finished the write request. Retaining those events for raw and validated objects provides two storage timestamps. Collector receipt and downstream use require evidence from those components. SageMaker Feature Store provides a managed analogue for submitted records: it adds service invocation and offline write timestamps alongside the event time supplied by the caller. [S3 event fields](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-content-structure.html) · [SageMaker offline store fields](https://docs.aws.amazon.com/sagemaker/latest/dg/feature-store-offline.html)

## Iteration

The Kedro backtest produces day-ahead features and scheduled model versions, then evaluates them. The [standalone evaluator](../../forecasts/WORKFLOWS.md#evaluate-saved-model-versions) reads those saved artifacts to forecast and score the requested period. Standalone training and inference read prices from the same verified snapshot as the backtest. The configured snapshot ID must match the saved manifest before prices enter feature construction. Metaflow orchestrates the fresh backtest in a tracked run. Its tracking step writes comparisons and artifacts to MLflow. The reproduction runner verifies saved artifacts and invokes the archived code in a separate attempt directory. Small fixtures permit local checks without provider access. Accepted reproducible runs archive the committed repository and its Pixi definitions, then install the locked `runtime` environment from that archive. The Pixi forecast feature supplies the locked runtime and development environments. The Copper Sushi publisher has its own dependencies. Record that revision, environment, configuration, seed and snapshot identifier. Exploratory runs with uncommitted code are marked as such and do not satisfy the reproduction guarantee; patch capture and replay are outside the first iteration. MLflow links to the Metaflow run; Metaflow records the MLflow run identifier. Reuse the platform's artifact and retry mechanisms.

### Plugins

A project-only extension can register a hook in `settings.py` or expose a command in `cli.py`. A shared Python package can declare `kedro.hooks` or `kedro.project_commands` entry points in `pyproject.toml`. See [Kedro extension choices](https://github.com/zoltanmaric/zaprega/blob/71a8a069bad84a294e0d2235dc74b0bc53089e6d/zaprega-wiki/knowledge/kedro/development.md#choosing-an-extension) and the [Kedro 1.8.0 entry point groups](https://github.com/kedro-org/kedro/blob/1.8.0/kedro/framework/cli/utils.py#L34-L42).

- [Kedro-MLflow](../literature/kedro-mlflow-datasets.md) can log a catalog output on save. Forecast replay also needs the exact revision of each input snapshot and the link to the parent Metaflow run. Those belong in the explicit run record.
- [Kedro-Docker 0.7.0](../literature/kedro-docker-release.md) can select pipelines when it builds an image. Its generated dependency install covers uv and requirements files. The forecast image uses the Pixi lock, so the generated template would need a different dependency install.
- [Kedro AzureML Pipeline](../literature/kedro-azureml-pipeline-package.md) shows how a plugin can turn named jobs into cloud submissions while leaving the Kedro graph in charge of dependencies. Its execution target is Azure ML. The forecast deployment uses Metaflow on AWS.

### Research-history

The research-record contract separates planning from execution. Proposal pages live under `coppersushi-wiki/price-forecasting/research/`; its `index.md` maps their status, relationships and recommended next choice. Proposals retain selection decisions and short outcomes linked to execution evidence.

MLflow retains accepted executions and scientifically informative failures. Setup checks and PR debugging use disposable stores. Each run retains the exact motivating proposal and selection decision as artifacts, identified by wiki path and Git revision, alongside its results and conclusion. One proposal can motivate multiple runs; later wiki edits do not change a run's frozen copy. Written reviews and unexecuted proposals are wiki records, not standalone MLflow runs. Saved run manifests identify exact inputs, code and configuration. Each comparison link identifies its parent execution. The offline viewer captures the review at export time. Re-export after a decision changes. A later review can invalidate or supersede that execution while its recorded scores stay fixed. [Run review](../../forecasts/execution/README.md).

The [forecast-experiment skill](../../.agents/skills/forecast-experiment/SKILL.md) owns the agent procedure. Agents maintain the records manually; workflow automation is planned. No separate research database or service is required.

## Cloud-execution

Terraform owns the Fargate queue, private versioned storage, IAM roles and Berlin schedules. Metaflow deploys two linear Step Functions workflows. Each uses the Linux runtime from the Pixi lock and an image identified by digest. The [operations runbook](../../forecasts/operations/README.md) describes the month pointer, dated object, independent first-read receipt and original-date retry.

The scheduled release binds the settings digest to numbered Step Functions versions after checking every literal, revision-qualified Batch job definition for the pinned ECR image. Step Functions publishes only the inspected revision. Later deployments can change the unqualified workflows while the scheduled definitions and their Batch references stay fixed. [Step Functions versions](https://docs.aws.amazon.com/step-functions/latest/dg/concepts-state-machine-version.html) · [PublishStateMachineVersion revision guard](https://docs.aws.amazon.com/step-functions/latest/apireference/API_PublishStateMachineVersion.html) · [AWS Batch SubmitJob job-definition revision](https://docs.aws.amazon.com/batch/latest/APIReference/API_SubmitJob.html)

The November 2026 AWS replay reproduced all ten prices in each of 96 quarters exactly for the November 24 delivery day. Two concurrent issuances left one dated S3 version. The November 25 attempt failed with 96 missing D−1 prices. Historical agreement proves numerical reproduction for the selected inputs. On-time delivery requires a scheduled live run and an independent reader receipt. [AWS acceptance record](../../specs/forecast-aws.html)

## Basis

- [Hello Interview: data modeling](https://www.hellointerview.com/learn/system-design/core-concepts/data-modeling): choose storage around access patterns.
- [Metaflow: data access](https://docs.metaflow.org/scaling/data): separate loading from feature construction; prefer built-in artifacts between steps.
- [MLflow: local tracking](https://mlflow.org/docs/latest/ml/tracking/quickstart/): record experiments and inspect results locally.
- [MLflow: tracking concepts](https://mlflow.org/docs/latest/tracking/): runs represent code executions; artifacts hold output files and supporting documents.
- [Metaflow: AWS execution](https://docs.metaflow.org/production/scheduling-metaflow-flows/scheduling-with-aws-step-functions): deploy flows through an existing cloud integration.
- [Metaflow: Batch settings](https://docs.metaflow.org/api/step-decorators/batch) and [AWS: Fargate suitability](https://docs.aws.amazon.com/batch/latest/userguide/when-to-use-fargate.html): supported execution and resource limits.
- [Metaflow AWS Terraform modules](https://github.com/outerbounds/terraform-aws-metaflow): reusable infrastructure building blocks.
