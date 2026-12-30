# Forecast operations on AWS

[Forecasts](../../README.md) · [Forecast input storage](../README.md)

Terraform provisions the operations bucket, image repository, Fargate queue, job roles and Berlin schedules. The schedules target numbered Step Functions workflows supplied by the forecast application. Public subnets route outbound HTTPS. Batch assigns public IPs to jobs, accepts no inbound connections and scales to zero.

The operations bucket retains versioned workflow artifacts, input pins and forecast evidence. It requires conditional creation for fit pointers, editions, receipts, bundles and attempts. The worker role can read the shared archive's `market-data/` prefix. The witness role can read the operations bucket and write first-read receipts.

```mermaid
flowchart LR
    pin["Live settings · versioned S3"] -->|Pin and image digest| bind["Prepare release"]
    deployed["Deployed Step Functions and Batch definitions"] -->|Inspect revision, image and roles| bind
    bind -->|Publish inspected revisions| versions["Numbered Step Functions versions"]
    bind -->|Release variables| terraform["Terraform"]
    pin -->|Verify settings and deadline| terraform
    versions -->|Check settings digest| terraform
    terraform -->|Provisions| resources["Private storage, ECR, Batch and roles"]
    terraform -->|Configures targets| schedule["Berlin Scheduler"]
    schedule -->|Explicit pin and scheduled time| versions
    click bind "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/operations/prepare_release.py"
    click terraform "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/infra/aws/main.tf"
```

[Release preparation](../../operations/prepare_release.py) · [Terraform root](main.tf) · [MLflow App and compatibility trial](mlflow/README.md)

## Manage the existing deployment

If the market archive bucket is unknown, use the [market archive runbook](../../../coppersushi/infra/lambda/README.md#market-archive-collection) to locate the deployed app state. Supply the current cache bucket as `market_archive_bucket`.

The private, gitignored `forecasts/infra/aws/.state/` directory in the primary checkout holds the authoritative Terraform state, release pins, variables and plans. All linked worktrees use the same directory. An existing deployment may link this path to its original directory to preserve file identity. Restrict access to the operator. Keep credentials in the AWS profile or secret store. If the lookup fails, recover the existing state and variables before running Terraform.

```sh
export AWS_PROFILE=YOUR_LOCAL_PROFILE
forecast_state="$(forecasts/operations/state-dir.sh)" || exit 1
pixi run --locked terraform -chdir=forecasts/infra/aws init
pixi run --locked terraform -chdir=forecasts/infra/aws output -state="$forecast_state/terraform.tfstate" -json
```

For a bound release, recover its pin and current enablement from the deployed daily schedule. Use these inputs even when the release is paused. For a deployment that has never been bound, use the bootstrap plan below.

```sh
daily_schedule=$(aws scheduler get-schedule --region eu-west-1 \
  --group-name coppersushi-forecast-operations --name daily-issue) || exit 1
PIN_SHA=$(printf '%s' "$daily_schedule" | jq -er   '.Target.Input | fromjson | .Parameters | fromjson | .config_pin | fromjson | .sha256 | select(test("^[0-9a-f]{64}$"))') || exit 1
enabled=$(printf '%s' "$daily_schedule" | jq -er   '.State | if . == "ENABLED" then "true" elif . == "DISABLED" then "false" else error("unknown schedule state") end') || exit 1
RELEASE_VARS="$forecast_state/$PIN_SHA.tfvars.json"
pixi run --locked terraform -chdir=forecasts/infra/aws plan \
  -state="$forecast_state/terraform.tfstate" \
  -var-file="$forecast_state/terraform.tfvars.json" \
  -var-file="$RELEASE_VARS" -var="schedules_enabled=$enabled" \
  -out="$forecast_state/forecast.tfplan"
pixi run --locked terraform -chdir=forecasts/infra/aws show "$forecast_state/forecast.tfplan"
```

For routine maintenance, confirm all three schedules keep their state, numbered targets and pin, and that the Scheduler role retains permission to start them. If the saved release file is missing or the plan changes these bindings, recover the matching variables before applying.

After reviewing the plan, apply it with `pixi run --locked terraform -chdir=forecasts/infra/aws apply -state="$forecast_state/terraform.tfstate" "$forecast_state/forecast.tfplan"`.

Use the outputs for the Metaflow deployment. Provide an immutable image digest from `repository_url`, the `metaflow_environment` variables, the witness role, and the Batch log group. The state machine names are `DeLuMonthlyFit` and `DeLuDailyIssue`. Keep the workflows' own schedule decorators off. Job definitions use `awslogs` with `awslogs-group` set to the `log_group` output and `awslogs-stream-prefix` set to `forecast`.

## Provision a new deployment

For a new deployment, create `forecasts/infra/aws/.state/` in the primary checkout. Save `terraform.tfvars.json` there with the existing `market_archive_bucket`. Set `forecast_state` to the absolute path of that directory and initialize Terraform as above. Plan with only the bootstrap inputs:

```sh
pixi run --locked terraform -chdir=forecasts/infra/aws plan \
  -state="$forecast_state/terraform.tfstate" \
  -var-file="$forecast_state/terraform.tfvars.json" \
  -out="$forecast_state/forecast.tfplan"
pixi run --locked terraform -chdir=forecasts/infra/aws show "$forecast_state/forecast.tfplan"
```

Review and apply this saved plan as above. The initial plan provisions a new private operations bucket and queue, and keeps the schedules disabled. Use the state lookup script after the first apply. The storage root and the shared archive remain separate.

## Bind and schedule a release

Use a full published forecast source revision and the matching image digest. A source archive must contain both workflow entry points. Use an existing image for release validation, or build from that full revision with `forecasts/operations/build-image.sh "$REPOSITORY:$REVISION" "$REVISION"`. Resolve the digest from ECR after publishing an image.

To stage a managed live release, supply the approved snapshot, model configuration, publication time and App ARN. Set `MLFLOW_APP` from the [MLflow Terraform output](mlflow/README.md#provision). Set `METHOD_APPROVAL` to the [owner approval file](../../operations/README.md#approve-a-training-method) for this exact configuration and image. The deploy command verifies the pinned ECR image and uses its embedded Git revision to load the workflows. The release command inspects the Batch job definitions and publishes the verified workflow revisions. These commands use the locked default environment, which includes Terraform.

```sh
pixi run --locked python -m forecasts.operations.stage \
  --bucket "$OPERATIONS_BUCKET" --snapshot "$SNAPSHOT" --config "$CONFIG" \
  --image-digest "$DIGEST" --archive-bucket "$MARKET_ARCHIVE_BUCKET" \
  --publication-time "$PUBLICATION_TIME" --mlflow-app "$MLFLOW_APP" \
  --method-approval "$METHOD_APPROVAL" > "$CONFIG_PIN"
pixi run --locked python -m forecasts.operations.deploy \
  --state "$forecast_state/terraform.tfstate" --config-pin "$CONFIG_PIN"
PIN_SHA=$(jq -er '.sha256' "$CONFIG_PIN")
RELEASE_VARS="$forecast_state/$PIN_SHA.tfvars.json"
pixi run --locked python -m forecasts.operations.prepare_release \
  --state "$forecast_state/terraform.tfstate" --config-pin "$CONFIG_PIN" > "$RELEASE_VARS"
```

For first binding or release replacement, add `-var-file="$RELEASE_VARS" -var="schedules_enabled=false"` to the bootstrap plan. Terraform verifies the pinned S3 body and both workflow versions. The monthly schedule starts on the last Berlin day at 11:00. The daily schedule starts at 11:00, and the deadline schedule starts a check-only execution at the pinned publication time. All three targets receive the same pin.

## Schedule and diagnose

Before enabling a managed release, check the next delivery month against the current `champion` and its exact S3 fit. This uses the same fit validation as the daily job. Set `FIT_MONTH` to the Berlin delivery month in `YYYY-MM` form.

```sh
pixi run --locked -e runtime python - "$CONFIG_PIN" "${FIT_MONTH:?Set the next delivery month}" <<'PY'
from datetime import date
from pathlib import Path
import sys

import mlflow
from forecasts.operations.flow_inputs import settings_from_pin
from forecasts.operations.jobs import _resolve_fit, _store
from forecasts.operations.registry import approved

pin, fit_month = sys.argv[1:]
settings = settings_from_pin(Path(pin).read_text(), scheduled_live="yes")
if settings.mlflow_app is None:
    raise SystemExit("The staged release has no managed MLflow App")
mlflow.set_tracking_uri(settings.mlflow_app)
registration = approved(settings.registry_model())
if registration is None:
    raise SystemExit("The registry has no champion")
_resolve_fit(_store(settings), settings, date.fromisoformat(f"{fit_month}-01"), pin=registration.fit)
print(registration.model_dump_json())
PY
```

For a mid-month recovery into an empty App, [approve and validate a seed fit](../../operations/README.md#approve-a-training-method) before enabling. At a scheduled rollover, the next month’s fit is created at the first issue cutoff. Verify archive coverage and confirm both jobs target the same release. If an existing fit has different inputs, retain its release through the last issue of that month and activate the new inputs at the next rollover.

[Retrieve, trace and retry a forecast](../../operations/README.md).

## Prove the deployment

Pixi locks Terraform 1.5.7 for deployment. Its experimental test command can exit successfully after finding zero tests. For the ten mocked schedule checks, set `TF_TEST_BIN` to the absolute path of a separate Terraform 1.17.2 executable and run:

```sh
: "${TF_TEST_BIN:?Set the path to Terraform 1.17.2}"
"$TF_TEST_BIN" version -json | jq -e '.terraform_version == "1.17.2"' &&
  "$TF_TEST_BIN" -chdir=forecasts/infra/aws init -backend=false &&
  "$TF_TEST_BIN" -chdir=forecasts/infra/aws test -filter=tests/scheduler.tftest.hcl
```

The expected summary is `10 passed, 0 failed`. Check the release command with the locked runtime:

```sh
pixi run --locked python -m unittest \
  forecasts.operations.tests.test_prepare_release forecasts.operations.tests.test_deploy
```

After applying the provisioning plan, inspect the Terraform outputs and the enabled Batch queue. Check the schedule group before handing off:

```sh
aws scheduler list-schedules --region eu-west-1 \
  --group-name coppersushi-forecast-operations --query 'Schedules[].[Name,State,Target.Arn]' --output table
```

Initial provisioning should show two disabled schedules. Applying release variables while disabled adds the overdue check and fixes both workflow version ARNs. Inspect each schedule with `aws scheduler get-schedule` and compare its target, configuration pin and cron to the saved release. The forecast application supplies the live fit, issue and witness checks before activation.

## Change or roll back a release

Keep a copy of the prior release variables and protect the authoritative state. Apply `schedules_enabled=false` with the active release variables. Check that all schedules are disabled and allow already-started executions and retries to finish. Apply the replacement release variables while paused. For rollback use the previous release variables and confirm the referenced S3 version and workflow versions still exist. To resume after the application checks, apply an enable-only plan using the selected release variables. Keep the bucket and its forecast evidence when pausing or changing a release.

Look up delivery failures in the Scheduler dead-letter queue. A started execution records its Batch job ID in Step Functions. Follow that ID to the job status and CloudWatch log stream.

The [account budget](../../../billing/README.md#batch-spending-controls) can block the forecast queue or terminate jobs. Reopening requires an operator.
