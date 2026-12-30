# Continuous integration

[`tests.yml`](tests.yml) checks Zaprega on every pull request, including drafts. Application checks run on non-draft pull requests and manual requests.
The Zaprega job verifies the locked files, refreshes from upstream main, and checks
the installed skills, shared instructions and PR template for drift.

## Automatic Zaprega updates

A [push to Zaprega main](https://github.com/zoltanmaric/zaprega/blob/main/.github/workflows/dispatch-copper-sushi.yml)
dispatches [Update Zaprega pin](update-zaprega.yml) on Copper Sushi main. It
generates the APM lockfile, deployed skills, shared instructions and PR template
and opens or updates the PR from `automation/zaprega-pin`. A separate job
[merges the checked head](merge-zaprega.yml) after the full non-draft Copper Sushi
suite succeeds. The squash is conditional on the tested PR head SHA. Copper
Sushi main can receive other changes while the suite runs.

The Copper Sushi environment `zaprega-pin-updater` stores `ZAPREGA_PR_TOKEN`.
Use a fine-grained token for Copper Sushi with Contents and Pull requests write.
It lets GitHub start the regular PR checks automatically. Zaprega's dispatch
credential has Actions write on Copper Sushi. Both environments admit only main.

To recover a failed dispatch or update, run **Update Zaprega pin** on main. If a
PR already has a failed test run for the same head, rerun that test run. If only
the merge step failed, rerun **Merge checked Zaprega update**. A stale test result
for a replaced head is ignored.

## Check groups

The selection job rejects tracked `CLAUDE.md` files at any depth, ignoring case, then chooses the check groups; the container check starts independently.

| Group | Responsibility | Reason for the boundary |
|---|---|---|
| Python | Four-worker app and agent-tooling tests, then forecast tests | Short forecast checks reuse the app environment. File-level pytest scheduling keeps module fixtures together. |
| Quality | Zaprega mypy policy, type checking, recursive Copper Sushi and forecast import-cycle checks and frontend contracts, types and tests | These checks share setup without occupying the app's test workers. |
| Ghost theme | Theme installation and validation | Independent of app checks; selected only for relevant changes. |
| Ghost hosting | Ansible setup, Terraform/Ansible checks, Nginx cache headers and purge endpoint tests | Network-dependent setup can overlap the other groups. |
| Container | Native publisher dependency and import check | Checks the publisher environment separately from development dependencies. |

Changes under `theme/` or `121gigawatts/theme/` select theme validation.
Changes under `121gigawatts/hosting/` select hosting checks. Changes to
`pyproject.toml`, `pixi.lock`, or workflow files select both. Manual runs select every group. Selection compares the PR
merge with its first parent, so checkout includes two commits. Superseded runs are cancelled.

## Setup choices

Check jobs use native Ubuntu runners and locked Pixi environments. Only the Python
job writes the shared Pixi cache; all groups can restore it without competing to save it.
Short checks share a job because another environment download can cost more than the check.

The native publisher smoke stage verifies the deployed handler imports without web frameworks.
It has no remote layer cache: downloading and publishing layers can cost more than rebuilding.
Run it locally with `docker buildx build -f coppersushi/infra/lambda/Dockerfile --platform linux/amd64 --target publisher-check .`.

The performance target is elapsed workflow time, including runner setup and cache
transfers. More jobs, cache hits or faster individual steps do not necessarily shorten
the longest chain of dependent work. Different runner CPUs also make a single
before/after workflow comparison inconclusive.

`monitoring.yml` checks changes to the independent monitoring component, including
draft PRs. One job installs its pinned Node/browser dependencies, runs local failure
fixtures, validates mocked Terraform plans and exercises three concurrent WebGL
contexts in the Lambda container. It never checks production, publishes metrics,
sends email or applies AWS resources. The production browser journeys are not CI tests.

## PR review checklist

The [review checklist](review-checklist.yml) runs on PR and review events, including drafts. Copper Sushi’s own `automation/zaprega-pin` branch targeting `main` skips this job and follows the automated update checks above. For other PRs, the job runs the action and template from the Zaprega revision in the PR base’s `apm.lock.yaml`. The job summary supplies the current answer digest and reviewer boxes. Follow the [shared review protocol](../../.agents/skills/pull-request/SKILL.md#review-findings) when submitting a verdict.
