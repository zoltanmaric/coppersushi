# Retrieve a DE–LU forecast

The reader needs AWS access to the private operations bucket and the release’s configuration pin. The [deployment runbook](../infra/aws/README.md#manage-the-existing-deployment) owns the shared private state directory. Use the pin for the release that issued the delivery date. The active release uses `live-pin.json`, and the November parity replay uses `replay-pin.json`.

```sh
export AWS_PROFILE=YOUR_LOCAL_PROFILE AWS_DEFAULT_REGION=eu-west-1
forecast_state="$(forecasts/operations/state-dir.sh)" || exit 1
pixi run --locked -e runtime python -m forecasts.operations.read \
  --config-pin "$forecast_state/replay-pin.json" --delivery-date 2026-11-24 > issue.json
jq '{delivery_date,mode,run_id,fit_receipt,availability,quarters:(.quarters|length)}' issue.json
```

The configuration pin is a JSON object with S3 bucket, key, version ID and SHA-256. It can be used from any authorized machine. To recover a live pin, inspect `METAFLOW_DEFAULT_PARAMETERS` in the first state of the numbered Step Functions version that issued the forecast. Keep prior release pins for earlier editions. The reader checks the dated object against its pinned fit and training manifest. The original release settings determine whether the fit comes from a numbered MLflow selection or the S3 month pointer. A live result also needs a matching on-time first-read receipt. Each UTC quarter has five CatBoost prices and five seasonal reference prices.

With an MLflow App in the release settings, the monthly Batch job registers its verified bundle and checks the downloaded copy before assigning `champion`. The daily job resolves that alias and conditionally writes its numbered selection to `fits/selections/YYYY-MM-DD.json` before issuing. A retry or independent read uses that saved selection. The reader exposes it as `fit_receipt.registration`. A missing selection fails a registry-enabled read, witness or replay. S3-only editions use their monthly fit and original S3-only release pin.


## Publish a witnessed forecast to the Observatory

The scheduled daily witness publishes the verified price curves to the site's private S3 origin under `data/forecasts/editions/YYYY-MM-DD.json`. CloudFront serves the dated object to the Observatory. A date becomes public after the forecast reader verifies its exact edition and on-time first-read receipt. The public JSON contains model and reference quantiles, the fit ID, deadline, issue and witness times, and edition digest, along with available clearing prices matched by UTC interval. Forecast inputs, private fit records and workflow traces stay in the operations bucket.

```mermaid
flowchart LR
    ops[("Operations S3")] -->|Edition and fit| witness["Independent Batch reader"]
    witness -->|First-read receipt| ops
    witness -->|Verified issue| publisher["Daily series publisher"]
    market["SMARD market collector"] -->|Refresh observed prices| publisher
    archive[("Market archive · private S3")] -->|Committed SMARD editions and raw receipts| publisher
    publisher -->|Dated series| site[("Site origin · private S3")]
    site -->|Verified edition JSON| cdn["CloudFront"]
    cdn -->|Selected delivery day| page["Forecast Observatory"]
    click witness "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/operations/README.md"
    click cdn "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md"
    click page "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/web/README.md"
```

[Site hosting](../../coppersushi/infra/lambda/README.md) · [Observatory](../web/README.md)

The [forecast deployment](../infra/aws/README.md) grants the witness role conditional writes and reads on the dated public objects in the site's market archive bucket. Apply that IAM change before binding a daily flow built with the publisher. The independent deadline check verifies the forecast and receipt without publishing. A failed public write is reported as an Observatory failure after forecast validation. Retry publication from the immutable receipt, including after the deadline. A refresh preserves the verified forecast and replaces the observed prices from the archive.

To publish earlier witnessed editions or repair an interrupted publication, supply the original release pin for a contiguous range of delivery dates. Repeat for each release. When upgrading a previously immutable public file, invalidate its dated CloudFront path after backfill so clients receive the combined series. An invalid or missing edition stops at the affected date.

```sh
pixi run --locked -e runtime python -m forecasts.operations.observatory \
  --config-pin "$CONFIG_PIN" --from-date 2026-12-05 --through-date 2026-12-05
```

## Approve a training method

For a live MLflow release, give `stage` an owner-authored JSON file using `--method-approval`. Include `config_sha256` for the exact config file, `image_digest` for the retained release image, `historical_comparison` and `staging_run` references, and the owner’s `decision`. Staging retains the approval in S3. Registration packages the frozen archive reference and a reusable example for the numbered version. A failed validation retains the issuer diagnostic in the dated attempt. Release binding and promotion check both hashes. A registry-enabled historical replay uses its own collection. To seed an empty live registry for a month with witnessed forecasts, or with a fit from an older image, include a `seed` with its exact `fit_receipt.fit` object pin, the witnessed `delivery_date` and the receipt’s `edition_sha256` in the same approval. The seed must match the month and configured inputs. The workflow compares the new issuer against that witnessed forecast using its frozen price evidence. The workflow replays and validates the numbered registration in the new release before assigning the alias.

## Replace or roll back an approved fit

Run the existing numbered monthly workflow with the original first-of-month trigger and `--replacement-reason REASON` on the retry command below. Batch builds the replacement with the same approved image and pinned release inputs. For example, a rerun can pick up corrected cutoff-eligible training evidence. The workflow retains a distinct candidate and validates its predictions before assigning the alias. Both approved fits remain eligible for that month. Retry the same release, trigger and reason to resume its retained candidate. Use a distinct reason for a new replacement.

Run `python -m forecasts.operations.rollback_model --config-pin PIN --version NUMBER --reason REASON` for a previously validated version eligible for the next delivery date. The command records the old and new versions in MLflow. If the registry response is interrupted, retry with the same version, reason and release pin. The command confirms an applied decision by reading back the alias. The next unpinned issue resolves the alias. Retries reuse their saved selection. Previous-month fits expire at rollover.

## Replay an issued forecast

Run `python -m forecasts.operations.replay_issue --config-pin PIN --delivery-date YYYY-MM-DD` with that edition’s release pin and `--image-repository ACCOUNT.dkr.ecr.REGION.amazonaws.com/REPOSITORY`. Authenticate Docker to ECR using the deployment profile. The replay runs the original digest-pinned issuer with networking disabled. It verifies the original S3 edition and first-read receipt, retrieves the fitted bundle by immutable S3 pins and uses the exact price values and evidence stored in the edition. It reports maximum differences for model and reference prices.

## Recover an interrupted registry write

Registration, promotion and rollback share one conditional S3 lock per model collection. A retry while another job holds the lock records that reason. If a stopped job leaves a lock behind, verify the job has ended and inspect the registry for its numbered version and alias. Read the current ETag under `model-release-locks/` and clear just that lock with a conditional S3 delete before retrying. Model bundles, monthly pointers and issue evidence remain immutable.

## Trace or retry

1. Follow `fit_receipt.fit` to the exact S3 version of the fit record. First-day fits use `fits/YYYY-MM.json`; every other fit date uses `fits/YYYY-MM-DD.json`. Its `files` map pins the model, seasonal reference, configuration and archive selection audit. The pointer records the training execution, code, image digest and input versions. The edition carries the daily lag evidence.
2. List `attempts/YYYY-MM-DD/` in the same bucket. Each attempt has a start record and a result with the stage, reason, input versions, and Batch job ID. Replays put these keys under `replays/NAME/`. A start without a result can identify a running or interrupted job. Inspect its Batch status, then its CloudWatch stream in `/coppersushi/forecast-operations/batch`.
3. If the attempt never started, inspect the corresponding `DeLuDailyIssue` or `DeLuMonthlyFit` execution history and the Scheduler group's dead-letter queue. In the daily state machine, inspect execution input: the independent deadline run carries `check_only=yes`. Its dated result identifies the first missing or invalid fit, edition or receipt. The producer execution history and scheduler delivery errors explain where issuance stopped. A missing monthly pointer requires the correct monthly fit. A gap in prices requires inspecting the receipts or snapshot rows listed by the scientific command.
4. Retry with the original scheduled instant and configuration pin. The first complete month pointer and first issue win conditional writes. A late recovery uses a separate replay namespace. Preserve the failed attempt and the dated evidence.

To retry a live release, use its numbered state machine version and the planned instant on the day before delivery. The command checks the version against the release pin and starts it with its deployed settings. Supply the last day of the preceding month for a monthly fit.

```sh
pixi run --locked -e runtime python -m forecasts.operations.retry \
  --workflow-arn "$WORKFLOW_ARN" --config-pin "$CONFIG_PIN" --scheduled-at "$SCHEDULED_AT"
```

### Recover a late issue as a historical replay

Keep the failed live attempt and its pin. Use the staging and deployment commands below with `CONFIG_PIN` set to a new file. Stage the original release's snapshot, configuration and image digest with a new `--replay` name and the original `--archive-bucket`. Deploy the unqualified workflows with this replay pin. Numbered live workflows keep their existing settings.

Run the monthly workflow first. Use `FIT_SCHEDULED_AT` for 11:00 Berlin on the day before the first delivery day of the month. Once that execution succeeds, run the daily workflow with `ISSUE_SCHEDULED_AT` set to 11:00 Berlin on the day before the original delivery date. Use timezone-aware ISO timestamps and the unqualified replay workflow ARNs in both commands.

```sh
aws stepfunctions start-execution --state-machine-arn "$MONTHLY_WORKFLOW_ARN" \
  --input "$(jq -nc --arg at "$FIT_SCHEDULED_AT" '{Parameters: ({scheduled_at: $at} | tojson)}')"
# Wait for the monthly execution to succeed before starting the daily workflow.
aws stepfunctions start-execution --state-machine-arn "$DAILY_WORKFLOW_ARN" \
  --input "$(jq -nc --arg at "$ISSUE_SCHEDULED_AT" '{Parameters: ({scheduled_at: $at} | tojson)}')"
# Read after the daily execution succeeds.
pixi run --locked -e runtime python -m forecasts.operations.read \
  --config-pin "$CONFIG_PIN" --delivery-date "$DELIVERY_DATE" > replay.json
```

The replay creates its own monthly fit and dated issue under `replays/NAME/`. It reconstructs from evidence eligible at the original cutoff and preserves the missed live result.

## Release

Provision [AWS resources](../infra/aws/README.md) with disabled schedules. Publish a permanent Git tag for the exact source revision before pushing the image to ECR. Retain this tag for every live and replay image so a fresh clone can recover its source after a branch is restacked. The builder requires the full source revision as the ECR tag. Deployment checks that tag against the revision label inside the digest-pinned image before archiving workflow source. Resolve the published digest with `aws ecr describe-images`. Use separate snapshot-only historical pins and archive-backed live pins.

```sh
REVISION=$(git rev-parse --verify "$REVISION^{commit}")
git push origin "${REVISION}:refs/tags/forecast-image/${REVISION}"
forecasts/operations/build-image.sh "$REPOSITORY:$REVISION" "$REVISION"
docker push "$REPOSITORY:$REVISION"
pixi run --locked -e runtime python -m forecasts.operations.stage \
  --bucket "$OPERATIONS_BUCKET" --snapshot "$SNAPSHOT" --config "$CONFIG" \
  --image-digest "$DIGEST" --replay november-parity > "$CONFIG_PIN"
pixi run --locked python -m forecasts.operations.deploy \
  --state "$forecast_state/terraform.tfstate" --config-pin "$CONFIG_PIN"
```

For a managed live release, follow [Bind and schedule a release](../infra/aws/README.md#bind-and-schedule-a-release). Its staging command supplies the market archive, publication time, MLflow App ARN and owner approval. Deploy both workflows with that pin, then prepare Scheduler’s release variables.

```sh
pixi run --locked python -m forecasts.operations.prepare_release \
  --state "$forecast_state/terraform.tfstate" --config-pin "$CONFIG_PIN" > "$RELEASE_VARS"
```

Release preparation checks the worker and witness roles and the image digest of every numbered Batch job definition. It publishes both verified Step Functions revisions as numbered versions. Use both values from `$RELEASE_VARS` in the [schedule rollout](../infra/aws/README.md#schedule-and-diagnose). A subsequent Metaflow deployment updates the unqualified workflows. Scheduler keeps using the selected versions.

Check the App’s approved version and its pinned fit for the active month before enabling the schedules. Each release needs a complete archive-first fit audit at the rollover cutoff.

To repeat the [November parity comparison](../../specs/forecast-aws.html), retrieve the replay with the reader above. Pass the frozen local forecast, its recorded SHA-256, the retrieved JSON and the original run settings to the comparator:

```sh
pixi run --locked -e runtime python -m forecasts.operations.compare \
  --oracle "$LOCAL_FORECAST" --oracle-sha256 "$LOCAL_FORECAST_SHA256" \
  --actual issue.json --config "$CONFIG"
```
