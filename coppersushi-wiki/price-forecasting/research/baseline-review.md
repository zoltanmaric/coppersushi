# Baseline diagnostic review

Retrospective synthesis, 2026-10-20. Motivating execution: `8a4c692855fb42eba39d5a3bfc7d6762`; forecast run: `d24461d3be8c819d9310ea55`. This is a written review, not a new computation or a preregistered experiment.

## Evidence

The [PR #105 review](https://github.com/zoltanmaric/coppersushi/pull/105#pullrequestreview-5583597223) reports:

- Weather-model 95% band coverage: January training 95.5% versus future 52.3%; September 95.3% versus 63.0%. Median absolute errors rise from 5.65 to 17.78 €/MWh and from 10.47 to 35.76 respectively.
- System 95% coverage is 63.7%, with 18.4% below and 17.9% above the band. Its 50% band covers 24.3%. Sorting alone does not explain the under-coverage.
- Weighted interval scores are 21.06 for prices/calendar, 16.35 with weather, 16.42 with demand and 16.34 for the selected system. Tiny differences do not establish improvement.

The [PR #112 review](https://github.com/zoltanmaric/coppersushi/pull/112#pullrequestreview-5583599100) reports signed predicted-minus-actual error around +10.20 €/MWh at 13:00–13:45 and −19.74 at 20:00–20:45; April and September have opposite average bias.

These numbers are attributed to the reviewers, not independently recomputed during record migration. They motivate investigation but do not separate overfitting from changing conditions or establish a code defect. All inspected January–September results are development evidence.

The [selected-system receipt](https://github.com/zoltanmaric/coppersushi/blob/4e11e2fcb2f08351cf30cb56727fc61dbd5bc8bb/forecasts/reports/evaluation.json) and [prices-only receipt](https://github.com/zoltanmaric/coppersushi/blob/b99bc7e6bb735b587f11b23cac17b5ebddb111f5/forecasts/reports/evaluation.json) share a snapshot and seasonal reference. The former selected demand for 23,520 quarters and weather for 2,684. Together these account for all 26,204 quarters. The 17 December 2026 check compared saved results without fitting again. These reports do not measure what customers received.

## Decision

Preserve the accepted baseline. Investigate further through the [candidate index](index.md); no candidate is selected and no execution is authorized by this review. Keep model changes separate from calibration, retain failures, and use fresh uninspected dates for confirmation after choices are fixed.

Preserve independent score and late-information checks. Before learned calibration, test that later outcomes and revisions cannot alter earlier calibration or predictions. Audit an ordinary day, a clock-change day and missing demand from source to features.

## Execution-history

The baseline had no proposal saved before execution. Its rationale and conclusion are explicitly retrospective. The table lists the original MLflow IDs. The managed App stores these as `original_mlflow_run_id` for migrated executions.

| Execution | MLflow run ID | Role |
|---|---|---|
| Quantile baseline | `a3149d4e7c624c46a4320fa95d2132db` | Accepted timed rerun; 445.963 seconds |
| Initial complete baseline | `71e7d7162c0d4947af5d2a48e3b39ed6` | Initial complete scores |
| Integration smoke check | `79cfbd0937c24755931e12f3c9f2eeb9` | Integration check |
| Interrupted exploratory baseline | `dba3c0f32c9f4fe38e552b8592de8d20` | KILLED. Original artifacts recovered in an isolated migration. |

The accepted execution reruns the unchanged baseline: predictions and scores match the motivating execution, and fresh-environment reproduction from S3 passes. Its forecast run is `3db10bdf199fdbaa012525ce`. On December 3, 2026, the current replay command restored its archived Python 3.12.13 runtime and original S3 snapshot. Predictions and scores matched within its recorded tolerance. The review findings above remain attributed to the original review, not independently recomputed diagnostics.

The accepted run retains `research/baseline/retrospective-rationale.json`, `research/baseline/conclusion.json`, and `research/review-2026-10-20/retrospective-review.json` with the original review comments and links. Frozen configuration, environment and input identities remain in its original `run/manifest.json`. No retrospective document is presented as a pre-execution proposal. [Restore or replay a retained execution](../../../forecasts/execution/README.md#run-and-reproduce).
