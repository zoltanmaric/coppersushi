# Copper Sushi 🍣
## Electricity tools and 1.21 Gigawatts
[![](coppersushi/frontend/assets/coppersushi-gif.gif)](https://121gigawatts.org/copper-sushi-power-flow-european-grid/)

This monorepo owns the power-flow and grid-constraint apps, price forecasting,
and the [1.21 Gigawatts Ghost theme and hosting](121gigawatts/README.md).
The power-flow app visualises optimisation solutions from
[`pypsa-eur`](https://github.com/PyPSA/pypsa-eur).

Product ownership: [Copper Sushi](coppersushi/README.md) contains the tools at
coppersushi.121gigawatts.org, including their frontend, pipelines and infrastructure.
[1.21 Gigawatts](121gigawatts/README.md) contains the blog at 121gigawatts.org.
[Forecasting](forecasts/README.md) owns the DE–LU day-ahead model, daily issue command and historical evaluation.
[Monitoring](monitoring/README.md) owns cross-product browser checks and outage emails.
[Billing](billing/README.md) owns the AWS account budget and spend alerts.

The web app is deployed
[**here**](https://121gigawatts.org/copper-sushi-power-flow-european-grid/),
along with an explanation of the main features.

The homepage `/` shows Critical Elements: prices and binding constraints.
`/cnec` opens the same map, and `/cnec/YYYY-MM-DD` selects a delivery day.
Power Flow is at `/opf-2024` (29 August 2024, hourly, on the 2025 grid). The CNEC view officially supports
delivery dates from **5 November 2025** onward. Historical publications through
31 October 2026 are verified; **2–9 June and 11 June 2026** are unavailable due to
[source gaps](coppersushi-wiki/jao-availability.md#historical-gaps). This cutoff does not apply to the separate OPF demonstration.

Both maps have header-free embeds: `/embed/cnec` (or `/embed/cnec/YYYY-MM-DD`)
and `/embed/opf-2024`. Critical Elements embeds retain their date, interval,
reference and element controls; URL query parameters work as on the full map.

```html
<iframe src="https://coppersushi.121gigawatts.org/embed/cnec"
        title="Critical Elements map" width="100%" height="650"
        style="border:0" loading="lazy"></iframe>
```

Model details: [power-flow architecture](coppersushi-wiki/sushi-2.md).

Networks are versioned with [Git LFS](https://git-lfs.com). Install `git-lfs` system-wide (`brew install git-lfs`)
so git works from any shell or IDE, run `git lfs install` once to register the filters that turn pointers into
files, then `git lfs pull`. The Pixi environment also includes `git-lfs` for commands run through `pixi run`.
Clone with `GIT_LFS_SKIP_SMUDGE=1` to skip the files, e.g. to run only the tests.

## System design

### Map publication

```mermaid
flowchart TB
    collector["Market collector · AWS Lambda"] -->|Poll by delivery day| publishers["Market publishers"]
    publishers -->|Auction prices and border spreads| collector
    collector -->|Raw receipts and validated editions| shared["Market data · private S3 archive"]
    shared -->|Archived timeout evidence| collector
    collector -->|Exhausted polls| incidents["Collector incident alerts · Lambda and DynamoDB"]
    shared -->|Published edition evidence| incidents
    incidents -->|Alarm and recovery| email["Operator email · SNS"]
    click incidents "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md#collector-incident-emails"
    grid["Grid and constraint data"] --> critical["Critical Elements ⚡️"]
    networks["Solved networks"] -->|Power Flow preparation| power["Power Flow 🍣"]
    power -->|Static results| maps["Copper Sushi maps · CloudFront"]
    critical -->|Published market days| maps
    critical -->|Origin manifest and first-publication evidence| deadline["Publication deadline check · Lambda"]
    deadline -->|Open gaps and heartbeat| alarm["CloudWatch alarms"]
    alarm -->|Missed publication deadline| email
    click deadline "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md#critical-elements-deadline-alarms"
    monitor["Website monitoring"] -->|Checks map pages| maps
    monitor -->|Checks article pages| blog["1.21 Gigawatts"]
    shared -->|Prices and spreads| critical
    click shared "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/pipelines/market_data/README.md"
    click critical "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/pipelines/cnec/README.md"
    click power "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/pipelines/powerflow/README.md"
    click monitor "https://github.com/zoltanmaric/coppersushi/blob/main/monitoring/README.md"
    click blog "https://github.com/zoltanmaric/coppersushi/blob/main/121gigawatts/hosting/README.md"
    click maps "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/frontend/README.md"
```

### Critical Elements ⚡️ daily briefing

```mermaid
flowchart LR
    posts["LinkedIn activity"] -->|Verified wording| archive[("Local archive")]
    map["Published map"] -->|Delivery quarters| archive
    archive -->|Posts and market history| editor["Reporting skill"]
    editor --> draft["Draft in chat"]
    draft -->|Selected map links| gif["Optional GIF"]
    click editor "https://github.com/zoltanmaric/coppersushi/blob/main/.agents/skills/critical-elements-report/SKILL.md"
```

The [reporting skill](.agents/skills/critical-elements-report/SKILL.md) keeps
`data/critical-elements-report/` local to the reporting checkout. Preserve that
ignored directory when moving the daily task. No publication credentials are needed.

### Day-ahead forecast

```mermaid
flowchart TB
    inputs[("Market archive and frozen snapshots")] --> research["Tracked forecast research"]
    inputs --> batch["DE–LU forecast · AWS Batch"]
    research -->|Run metadata and scores| app["SageMaker MLflow App"]
    research -->|Retained artifacts| artifacts[("MLflow artifacts · private S3")]
    batch -->|Register and approve fitted versions| app
    app -->|Approved version and artifact location| batch
    batch -->|Upload model bundles| artifacts
    artifacts -->|Download approved bundle| batch
    batch -->|Fits, dated pins and editions| operations[("Forecast operations · private S3")]
    operations -->|Edition and first-read receipt| reader["Forecast reader"]
    research -->|Verified historical run| web["Forecast Observatory publisher"]
    web -->|Historical edition| website[("Website S3 · site/")]
    website -->|Page and release files| edge["CloudFront directory lookup"]
    edge -->|Forecasts page URL| browser["Observatory reader"]
    click edge "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md#static-product-pages"
    web -->|Stage release| localSite[("Local site directory")]
    localSite --> preview["Flask preview"]
    preview -->|Local page| browser
    click preview "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/frontend/packaging/preview.py"
    click web "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/web/README.md"
    click inputs "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/inputs/README.md"
    click research "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/execution/README.md"
    click batch "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/README.md"
    click app "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/infra/aws/mlflow/README.md"
    click reader "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/operations/README.md"
```

Components: [Ghost hosting](121gigawatts/hosting/README.md), [CNEC browser](coppersushi/frontend/README.md), [publication](coppersushi/pipelines/cnec/README.md),
[market data](coppersushi/pipelines/market_data/README.md), [daily forecast](forecasts/README.md),
[forecast registry and tracking](forecasts/infra/aws/mlflow/README.md),
[grid catalog](coppersushi/pipelines/grid/README.md), [OPF](coppersushi/pipelines/powerflow/README.md).
Prepared CNEC data is independent of request-time Python calculations. CloudFront serves the static CNEC shell and prepared files from private S3; OPF uses the same static hosting boundary.
The local Flask server previews those same files.

## Working with Agents
The repository is developed with coding agents (Claude Code and Codex), and the tooling for that is
part of the repository:

- [`AGENTS.md`](AGENTS.md) holds the rules the agents follow here. Every directory with rules of its own
  has one.
- [`.agents/skills/`](.agents/skills/) holds the skills those rules invoke. The wiki skill, pull-request skill and its supporting skills come from [Zaprega](https://github.com/zoltanmaric/zaprega). Its deployed files are checked in, so a fresh clone works in both Codex and Claude. [CI refreshes them when Zaprega main moves](.github/workflows/README.md#automatic-zaprega-updates). For a local refresh, run `apm update --yes` and `ruby .github/workflows/zaprega-sync.rb refresh`.
- [`coppersushi-wiki/`](coppersushi-wiki/) holds domain knowledge and design decisions. [`specs/`](specs/) holds the working design specs.

[Git hooks](git-hooks/README.md) owns the repository-wide checkout guard, its installer and tests.

## Local Installation
Install [Pixi](https://pixi.sh) 0.77.1 and Git LFS (for Git outside Pixi, including the IDE).
Supported development platforms are Apple Silicon macOS 15+ and Linux x86-64 (glibc 2.28+).
The default interpreter is Python 3.14.10. From the repository root, one command installs the locked environment:

```sh
pixi run --locked setup
```

Repeat the same command after pulling dependency changes. No credentials, solver runs,
cloud resources or large datasets are needed for setup or tests.
The standalone [CNEC browser](coppersushi/frontend/README.md) owns selection, market arithmetic
and map rendering. It loads prepared interval files; browsing never calls the
upstream market APIs. `setup` and `dev` build its assets with locked npm dependencies.
After changing frontend sources, run `pixi run frontend-build`; after changing wire
models, run `pixi run frontend-contracts`. `pixi run frontend-test` checks contract
drift, TypeScript and interaction behavior.

`pyproject.toml` defines Python packages and Pixi tools; `pixi.lock` pins both platforms.
Use `pixi add` / `pixi add --pypi` to change dependencies and commit both files.

In PyCharm, select an **existing local Python interpreter** at
`<checkout>/.pixi/envs/default/bin/python`. No Conda executable or Pixi plugin is needed.
Exclude `.pixi` from indexing. The default environment covers the app, forecasts and Ghost hosting Python;
the package is installed editable, so imports also work outside the repository directory.
Use Pixi to change packages, rather than the IDE's package installer.

`pixi run --locked <command>` supplies the environment's tools and activation variables.
Direct IDE Python runs use the interpreter's packages; external tools invoked by name
may also need the Pixi environment's `bin` directory on the run configuration's `PATH`.

## Local development

Run `pixi run --locked dev` from the repository root after setting the [Mapbox token](#mapbox-token).
Open [Critical Elements ⚡️](http://localhost:8050/cnec/) or [Power Flow 🍣](http://localhost:8050/opf-2024).

The command builds local frontend assets. The [preview server](coppersushi/frontend/packaging/preview.py)
reads published map data. You can browse both maps without a local solved network or producer catalogs.
For an unpublished network, follow [Preview a candidate network](coppersushi/pipelines/powerflow/README.md#preview-a-candidate-network).

For the Forecast Observatory, follow the [Forecasts preview instructions](forecasts/web/README.md).
Use `pixi run --locked dev --forecast-run RUN_DIRECTORY` to prepare and serve
[Forecasts](http://localhost:8050/forecasts/) alongside the maps. Static pages under
`coppersushi/data/browser/site/` follow the [production directory convention](coppersushi/infra/lambda/README.md#static-product-pages).

### Mapbox Token

Register for a token at [mapbox.com](https://www.mapbox.com/), then paste it into
`.secrets/.mapbox_token` or export it as `MAPBOX_TOKEN`.

### Local producer data

`pixi run --locked setup-app` pulls the solved
network, downloads cached locator inputs and builds catalogs and country outlines
under ignored `coppersushi/data/`. `pixi run --locked check-data` validates those
local inputs. Use `pixi run --locked setup-data --refresh` to refresh them, or add
`--day YYYY-MM-DD` to select an additional domain seed day.

### Market Data

The publisher loads constraints through JAO and reads day-ahead prices from the
shared market archive. It labels zones with prices derived from JAO border spreads.
To prepare a day locally or publish it to S3, see the
[prepared CNEC data runbook](coppersushi/infra/lambda/README.md#prepared-cnec-data).
The [CNEC pipeline](coppersushi/pipelines/cnec/README.md) owns the publication contract.

## Running the Tests
```bash
pixi run --locked test
```
This runs app tests, forecast tests, forecast type checks, Ghost theme validation
and hosting configuration checks. Node 22, Yarn, Terraform, Make and Ansible are
installed by the same setup command. Theme npm packages retain `121gigawatts/theme/yarn.lock`;
Terraform providers retain their `.terraform.lock.hcl` files.
The tests run against small checked-in fixtures in each owning component’s `testdata/`, never against the
networks. Tests require no Mapbox token; they build figures without fetching map tiles.

See the [CI design](.github/workflows/README.md) for GitHub Actions check groups,
parallelism, cache choices and the local container check.

## Solving a day with PyPSA-Eur
The networks in `coppersushi/networks/` are produced by [PyPSA-Eur](https://github.com/PyPSA/pypsa-eur),
run from a **sibling checkout** at `../pypsa-eur` pinned by `pypsa-eur.pin` (repository URL and
commit) with the configuration in `coppersushi/config/coppersushi.yaml`. Set it up once:
```bash
git clone https://github.com/PyPSA/pypsa-eur.git ../pypsa-eur  # the runner fetches the pinned commit from the URL in pypsa-eur.pin
(cd ../pypsa-eur && pixi install)
```
Then, from this repository:
```bash
pixi run --locked python -m coppersushi.pipelines.powerflow.data_sources.pypsa_eur solve
```
checks the sibling out at the pinned commit, runs the workflow (a first run downloads about
20 GB and takes an hour on a fast connection; later runs take minutes) and writes the solved
network to the gitignored `coppersushi/networks/candidates/opf-<day>-<pin>.nc`, ready to [preview locally](coppersushi/pipelines/powerflow/README.md#preview-a-candidate-network). Iterate as often as you like; when a solve is the one to keep,
```bash
pixi run --locked python -m coppersushi.pipelines.powerflow.data_sources.pypsa_eur promote coppersushi/networks/candidates/opf-<day>-<pin>.nc
```
copies it to `coppersushi/networks/opf-<day>.nc` and stages it — committing is the sanction, and each
committed version is a Git LFS object kept forever. Set `PYPSA_EUR_DIR` to use a checkout elsewhere. Design: [`coppersushi-wiki/pypsa-eur-sibling.md`](coppersushi-wiki/pypsa-eur-sibling.md).

## Production deployment

CloudFront serves the static app and prepared files from private S3. Follow the
[deployment runbook](coppersushi/infra/lambda/README.md) to publish frontend or hourly OPF updates.
Only market-data preparation uses a Lambda image; public page requests do not.

Dependencies compose in `pyproject.toml`: `build` adds PyPSA for offline figures and
`dev` adds local analysis and development tools. The native publisher image has its
own handler and omits the frontend and solved networks. Candidate solves remain
viewable locally through Dash.

## Polish export-cap investigation

`python -m scripts.polish_export_caps --start 2026-08-14 --end 2026-11-13`
collects published caps, Polish positions, Germany–Luxembourg/Czechia/Slovakia prices and PSE morning upward-reserve
purchases and requirements. The explainer counts active export caps, strict price comparisons,
and pre-submission procurement with explicit coverage gaps. The default zero-cap view includes
nonbinding limits; linked views cover binding caps and all published caps. Nonzero morning
procurement differences are coloured by cap status, with separate population and coverage counts.
The linked case table lists every published-cap MTU with purchased upward capacity at least
equal to the pre-submission requirement, including filters and a full CSV export. It writes resumable inputs, interval and summary CSVs, coverage, failures and an
interactive `report.html` under ignored `data/polish-export-caps/`. Electricity Maps credentials
use the existing environment/file configuration; `--price-token-file` selects another local file.
The output contains licensed price data and must not be committed or published.
Each newly fetched input has a retrieval sidecar with query URLs, UTC fetch start/end and a content hash. `coverage.json` includes the observed retrieval span and marks legacy undated or missing source caches explicitly; resuming never invents their fetch date.
See the [investigation](coppersushi-wiki/polish-export-cap-investigation.md) for interpretation.
