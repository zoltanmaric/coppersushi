# Forecast MLflow App

The SageMaker MLflow App tracks forecast runs and model versions. Its dedicated private S3 bucket retains artifact versions. The Batch worker calls the App for model metadata and transfers artifact bytes directly with S3. The compatibility trial registers a historical fit in the `de-lu-day-ahead-trial` collection and replays its numbered version through the same issuer used by Batch.

### Registry and issuance

```mermaid
flowchart TB
    monthly["Monthly Batch fit"] -->|"Lock registry writes"| source[("Forecast operations · S3")]
    source -->|"Pinned method approval"| monthly
    monthly -->|"Register and approve"| app["SageMaker MLflow App"]
    monthly -->|"Upload model bundle"| artifacts[("MLflow artifacts · private versioned S3")]
    app -->|"Champion and artifact location"| daily["Daily Batch issuer"]
    artifacts -->|"Download numbered model bundle"| daily
    daily -->|"Retain version selection and forecast"| source
    source -->|"Read pinned selection and forecast"| witness["Independent Batch reader"]
```

### Compatibility trial

```mermaid
flowchart TB
    source[("Forecast operations · S3")] -->|"Pinned historical fit"| trial["Trial registration"]
    trial -->|"Register trial version"| app["SageMaker MLflow App"]
    trial -->|"Upload model bundle"| artifacts[("MLflow artifacts · S3")]
    app -->|"Numbered version and artifact location"| replay["Forecast issuer in a fresh process"]
    artifacts -->|"Download model bundle"| replay
    source -->|"Pinned snapshot"| replay
    replay -->|"Reproduced quantiles"| compare["Compare identical delivery quarters"]
    oracle["Saved November 24 forecast"] -->|"Expected quantiles"| compare
    compare -->|"Maximum difference by method"| result["Trial result"]
```

[Forecast overview](../../../README.md) · [Forecast operations on AWS](../README.md) · [Trial entry point](../../../operations/mlflow_trial.py) · [Design](../../../../specs/forecast-mlflow.html)

## Provision

Use the AWS profile and shared state directory from the [AWS forecast runbook](../README.md#manage-the-existing-deployment). The app uses a separate state file, `mlflow.tfstate`.

```sh
forecast_state="$(forecasts/operations/state-dir.sh)"
pixi run --locked terraform -chdir=forecasts/infra/aws/mlflow init
pixi run --locked terraform -chdir=forecasts/infra/aws/mlflow plan \
  -state="$forecast_state/mlflow.tfstate" -out="$forecast_state/mlflow.tfplan"
pixi run --locked terraform -chdir=forecasts/infra/aws/mlflow show "$forecast_state/mlflow.tfplan"
pixi run --locked terraform -chdir=forecasts/infra/aws/mlflow apply \
  -state="$forecast_state/mlflow.tfstate" "$forecast_state/mlflow.tfplan"
tracking_uri=$(pixi run --locked terraform -chdir=forecasts/infra/aws/mlflow output \
  -state="$forecast_state/mlflow.tfstate" -raw tracking_uri)
```

To grant the forecast Batch worker access, include `-var="forecast_worker_role_name=ROLE_NAME"` when planning. Obtain the role name from the existing forecast stack’s `batch_task_role_arn` output. Stage forecast settings with `--mlflow-app "$tracking_uri"` to enable registration and alias resolution. Replay settings use their own registered model name.

## Repeat the compatibility trial

Use the locked forecast runtime with the [AWS MLflow authentication plugin](https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow-track-experiments.html). The AWS profile must work with boto3. If the AWS CLI can authenticate but boto3 cannot, configure a profile with `credential_process` invoking `aws configure export-credentials --format process` for the working profile.

Use `replays/release-parity/fits/2026-11.json` in the operations bucket. Save its bucket, key, version ID and SHA-256 as an object pin. Materialize the exact `snapshot_files` and bundle `config.json` listed by the fit, checking their version IDs and checksums. Use the independent oracle and checksum from the [forecast replay record](../../../../specs/forecast-aws.html).

```sh
pixi run --locked -e runtime python -m forecasts.operations.mlflow_trial \
  --tracking-uri "$tracking_uri" --snapshot "$snapshot" --delivery-date 2026-11-24 \
  --result "$registration" register --fit-pin "$fit_pin"
pixi run --locked -e runtime python -m forecasts.operations.mlflow_trial \
  --tracking-uri "$tracking_uri" --snapshot "$snapshot" --delivery-date 2026-11-24 \
  --result "$verification" replay --registration "$registration" --config "$config" \
  --oracle "$oracle" --oracle-sha256 "$oracle_sha256"
```

Repeat registration to check that it returns the same version. The replay needs only the registration record, pinned snapshot, configuration, oracle and a project checkout. The model bundle comes from MLflow.

## Trial result

On December 3, 2026, the Ireland App accepted the November fit with MLflow client 3.17.0 and AWS plugin 0.7.0. Repeating registration returned version 1. The trial alias resolved to version 1. A fresh process downloaded the registered model and reproduced all 960 prices exactly over 96 UTC quarters. Both the model and seasonal reference had a maximum absolute difference of 0 €/MWh.

The archive-reference trial registered the December 4 fit in the isolated `de-lu-day-ahead-reference-review-e4eea3b2` collection. Repeat registration returned version 1. After removing the local reference file, the numbered model’s saved request reproduced both sets of prices exactly across all 96 quarters.

## Live release evidence

The December 4 forecast used registry version 1. EventBridge started daily workflow version 6 at 11:00:30 Berlin on December 3. That workflow used source revision [`496e5b6e`](https://github.com/zoltanmaric/coppersushi/commit/496e5b6e). The independent reader verified 96 quarters at 11:04:16, before the 11:15 deadline. Replaying the saved fit and input evidence reproduced all 960 model and reference prices exactly.

## Recover access and approval

Recover the App ARN from the shared Terraform state and check the App before recreating resources. If Terraform state is lost while the App exists, import the existing App by ARN and recover its artifact bucket and role before planning. An outage leaves previously issued forecasts readable from their S3 selection and receipt.

If an App has to be replaced, deploy its ARN in a new forecast release. Include the exact fit and a witnessed forecast as `seed` in the [owner approval](../../../operations/README.md#approve-a-training-method) and run the monthly workflow for the eligible month. That workflow reads the existing pinned S3 fit, verifies a new numbered registration and assigns its alias. Keep both release pins. Historical forecasts retain their original registry selection and S3 model pins. An App replacement requires recovering research metadata from the managed service or rerunning the retained migration. S3 fit and forecast files alone carry model and edition provenance.
