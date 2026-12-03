# Tracked forecast execution

[Forecast overview](../README.md) · [Reproducibility contract](../../coppersushi-wiki/price-forecasting/forecast-infrastructure.md#promise)

[Runner](run.py) freezes the repository, run configuration, proposal and Pixi definitions. [Metaflow](flow.py) runs the [registered Kedro backtest](../backtest/pipeline.py) in its backtest step and checkpoints the resulting report. [Tracking](tracking.py) records the execution, method comparisons and final manifest in MLflow.

Resuming the backtest step runs feature construction, training and evaluation again. Use direct Metaflow resume only for debugging in a disposable tracking store. Resuming at tracking reuses the saved report and the original MLflow parent run. It creates new comparison runs, so a retry after partial logging can duplicate comparisons. A parent already marked failed keeps that status even if the retry succeeds. For a result you intend to retain, start a fresh tracked run through the forecast launcher.

Retained runs require `FORECAST_MLFLOW_APP` set to the [managed tracking URI](../infra/aws/mlflow/README.md). MLflow retains the run files, comparison scores, and the Metaflow run with its referenced artifacts. Use `--exploratory` for disposable local tracking. A clean checkout can restore a completed execution by its forecast run ID. For a failed retained execution, inspect the available artifacts under `run/`, the Metaflow archive under `metaflow/` and the evidence status tags in the App.

Migrate selected legacy executions with `python -m forecasts.execution.migrate_tracking ORIGINAL_MLFLOW_RUN_ID ...`. Set `FORECAST_DATA_ROOT` to the original store during migration. The command keeps original run IDs and timestamps, copies comparisons and artifacts, and verifies completed runs against their original file manifest and lock format. The reproduction launcher reads the original lock format. Pre-Pixi records use the recorded Python version, requirements lock and archived S3 replay command. Missing or corrupt files and missing Metaflow evidence remain visible on the failed import. Restore the named files and retry the same import.

The workflow archive’s `ForecastEvaluation/RUN_ID/parameters/config.json` contains the verified configuration bytes. Read that entry after moving the archive to another machine. Older Metaflow metadata may still reference its original local IncludeFile URL.

## Run and reproduce

Run from a clean checkout at the repository root with a committed research proposal.

```sh
pixi run --locked python -m forecasts.run run --snapshot "$BASELINE_SNAPSHOT" --proposal coppersushi-wiki/price-forecasting/research/prices-only-baseline.md
pixi run --locked python -m forecasts.run reproduce RUN_ID --snapshot "$BASELINE_SNAPSHOT"
```

For Pixi runs, the runner installs the locked `runtime` from the archived code. For pre-Pixi runs, put the recorded Python version on the path and supply the original snapshot’s S3 profile and bucket. Package downloads require network access when the cache is incomplete. Reproduction executes the archived revision’s replay command in a fresh attempt directory. At this revision, replay supplies the source run’s saved features and verified monthly model versions to the standalone evaluator, then compares predictions and scores with the originals on the recorded platform. The reproduction command writes its verification locally. MLflow records the original tracked execution. Supply `--profile` and `--bucket` together in place of `--snapshot` to load the archived snapshot from S3.

The data root defaults to `data/forecasts/`. Keep `runs/` to preserve code, environment, configuration and model artifacts. Each reproduction attempt has its own directory under `reproductions/RUN_ID/`, with its status in `attempt.json` and successful verification in `result/verification.json`. Set `FORECAST_DATA_ROOT` consistently for execution, reproduction and review to use a separate store. For smoke tests, use a temporary store and `run --exploratory` to execute the current checkout.

## Review in MLflow

```sh
pixi run --locked mlflow ui --backend-store-uri "sqlite:///${FORECAST_DATA_ROOT:-$PWD/data/forecasts}/tracking/mlflow.db" --host 127.0.0.1 --port 5001
# In another terminal:
pixi run --locked python -m forecasts.review_views --run MLFLOW_RUN_ID
```

For retained runs, keep `FORECAST_MLFLOW_APP` set and pass `--url` with the base URL of the opened App web UI, up to its `/#/` fragment. For a disposable run, unset `FORECAST_MLFLOW_APP` and use the local UI above.

Use the parent execution’s MLflow ID. The command installs the versioned [shared views](review-views.json) and prints links to its method comparisons, ordered by weighted interval score, and the experiment’s execution history. Comparison durations measure result logging. The parent duration spans orchestration and computation.

```sh
pixi run --locked python -m forecasts.review --run MLFLOW_RUN_ID --conclusion "$CONCLUSION_JSON"
```

The conclusion provides `result`, `limitations`, `decision` and optional `evidence_artifacts` or `evidence_status`. The command saves it under `research/conclusion.json` by default and updates the run’s Notes. Use the [viewer](../web/README.md) to explore a saved run.

## Issued forecast scores

When realised prices are available in a verified snapshot, use `python -m forecasts.execution.issued_quality --config-pin PIN --delivery-date YYYY-MM-DD --truth-snapshot SNAPSHOT` to record weighted interval score, median error, 50% and 95% interval coverage and interval widths. The [issued scoring graph](../evaluation/issued.py) matches the saved edition to the latest realised price for each UTC quarter and requires complete coverage. The command records the resulting scores in MLflow with the saved model version and truth snapshot.
