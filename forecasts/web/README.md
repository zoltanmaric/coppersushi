# Forecasts

[Forecast overview](../README.md) · [Tracked execution](../execution/README.md)

Build the pinned React graph viewer once before publishing a source-matched run.

```sh
npm ci --prefix forecasts/web/graph
npm run --prefix forecasts/web/graph build
```

To read the computation in a fresh checkout, open the [stage and connection definitions](pipeline.json). To explore them with results, export a saved run from the repository root. The exporter reads the run’s latest decision from its MLflow store. Set `FORECAST_DATA_ROOT` to the directory containing `tracking/` when that store lives outside the default data root.

```sh
pixi run --locked python -m forecasts.explain --run data/forecasts/runs/RUN_ID --output data/forecasts/explainers/RUN_ID
```

Open the exported `index.html` in a browser. Keep it with the adjacent scripts, styles and `data.js` for offline use. Choose a new directory for each export. Re-export after a review decision changes.

The viewer shows individual delivery days, model and reference quantiles, full-period and monthly scores, and run provenance. **How it works** links to the executable Backtest graph, with sibling links for Training and Inference. Copy the whole export directory to read the graphs offline. The publisher uses the [named workflows](../WORKFLOWS.md) and Kedro-Viz’s named flowchart responses. Each graph describes the declared calculation for the recorded source. Exploratory records and revisions whose source cannot be verified show their reason on the graph page.

The [Zaprega viewer](https://github.com/zoltanmaric/zaprega/tree/kedro-viz-embed-v0.2.1/packages/kedro-viz-embed) builds the React bundle, isolates browser history and handles graph visibility. The npm lock pins it independently of the agent harness. Zaprega checks the named graphs and inherits the page color scheme. The Observatory supplies the registry, controls, revision links and fallback policy.

**How it works** owns the forecast architecture. Edit its stages and explanations in [pipeline.json](pipeline.json). The [exporter](explain.py) verifies consumed artifact hashes and reconciles scores against predictions. When a linked wiki page changes, review the narrative and update [sources.json](sources.json). The forecast CI suite checks each recorded SHA-256 against the wiki file and its committed bytes using the export validator.

Run the Chromium check with a source-matched export and one whose graph is unavailable.

```sh
node forecasts/web/graph/browser-test.cjs MATCHED_EXPORT UNAVAILABLE_EXPORT
```

Run the DOM integration check against an export.

```sh
npm install --prefix data/forecasts/ui-test --no-save jsdom@26.1.0
NODE_PATH="$PWD/data/forecasts/ui-test/node_modules" node forecasts/web/tests/viewer.cjs data/forecasts/explainers/RUN_ID
```

## Daily AWS editions

With the forecast AWS profile and region configured, include every delivery date
from the first live issue through the last elapsed publication deadline:

```sh
pixi run --locked python -m forecasts.explain --run data/forecasts/runs/RUN_ID \
  --aws-from 2026-11-30 --output data/forecasts/explainers/NEW_EXPORT
```

The exporter reads the three EventBridge schedules and the settings pin bound
to the daily workflow. For each earlier release, add
`--prior-release LAST_DELIVERY_DATE PIN_FILE` using its retained live pin.
The [operations reader](../operations/README.md) checks the edition, monthly fit
and on-time first read. Each due date appears even if verification fails.
The browser opens the latest day and can switch between the two methods.
The export is a dated offline snapshot. Run the command again to include new issues.

## Local Observatory

Build the graph viewer as above. From the repository root, run
`pixi run --locked dev --forecast-run RUN_DIRECTORY` with a saved run and its
MLflow store configured. Open [Forecasts](http://localhost:8050/forecasts/).
Each build stages the same entry page and versioned assets used for S3 publication
under `coppersushi/data/browser/site/forecasts/`. Repeat the command after edits.
Plain `pixi run --locked dev` serves the last staged release. Remove that local
directory when you no longer need its releases.

Dev fetches the public schedule and dated editions through CloudFront. For an
offline test, add `--forecast-editions DIRECTORY` pointing to `schedule.json`
and `YYYY-MM-DD.json` files. Missing local files return 404.

## Public Observatory

The public page at `/forecasts/` requests the latest due delivery day when it opens. The browser reads the Berlin publication time from `schedule.json` beside the dated editions. Release binding publishes that time from the same pin as the deadline check.
The [witness publisher](../operations/README.md#publish-a-witnessed-forecast-to-the-observatory) writes each dated edition independently of the page build.
The daily series contains one point per UTC quarter, with forecast quantiles by method and an optional realised price. The issued publisher aligns the observed DE–LU prices from the [market archive](../../coppersushi/pipelines/market_data/README.md). Historical exports use the prices recorded with the saved predictions. Both views use the same chart and table.

How it works loads Kedro-Viz when the graph comes into view. Selecting a pipeline updates the same React component with its registry data. A [workflow](../../.github/workflows/forecast-graphs.yml) builds its graph on pushes to main. The viewer links the displayed revision and reports when it serves the bundled graph.

After building the graph viewer, publish from the
release checkout with `python -m forecasts.web.publish --run RUN_DIRECTORY --bucket WEBSITE_BUCKET`.
Choose the baseline approved for public display. The command builds the page in a
temporary directory, uploads a complete edition under a unique release prefix in `site/forecasts/`, then
replaces the public entry page. Readers already on an edition keep its files.
The saved-run graph requires matching pipeline source. When the release checkout
differs, the historical graph page displays the exporter’s reason. Invalidate
`/forecasts*` on the website distribution after publication. The hosting configuration
and production state belong to the [site runbook](../../coppersushi/infra/lambda/README.md).

```mermaid
flowchart LR
    run["Verified historical run"] --> publisher["Observatory publisher"]
    publisher -->|Page, graph and forecast data| site[("Private S3 cache bucket")]
    site -->|site/ · directory lookup| edge["CloudFront"]
    site -->|data/forecasts/editions/ · prepared data| edge
    publisher -->|Stage release| localSite[("Local site directory")]
    edge -->|Published schedule and editions| preview
    localSite --> preview["Flask preview"]
    preview -->|/forecasts/| reader
    click preview "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/frontend/packaging/preview.py"
    binding["Scheduled release binding"] -->|Publication time| site
    witness["Forecast witness"] -->|Verified issue| series["Daily series publisher"]
    series -->|Forecast and available actuals| site
    workflow["GitHub Actions · main"] -->|Registry and revision| graphs[("GitHub graph branch")]
    edge -->|Page, editions and clearing prices| reader["Reader's browser"]
    graphs -->|Current pipelines| reader
    collector["Market collector"] -->|Archive SMARD editions| site
    site -->|Archived price revisions| series
    collector -->|Refresh observed prices| series
    click collector "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/pipelines/market_data/README.md"
    click witness "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/operations/README.md"
    click workflow "https://github.com/zoltanmaric/coppersushi/blob/main/.github/workflows/forecast-graphs.yml"
    click publisher "https://github.com/zoltanmaric/coppersushi/blob/main/forecasts/web/publish.py"
    click edge "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md"
```

To check the embedded React graph and registry fallback locally, start the
[local Observatory](#local-observatory) and run:

```sh
node forecasts/web/graph/current-browser-test.cjs http://127.0.0.1:8050/forecasts/#trace --hosted
```

The test routes the production hostname to that local build and supplies successful,
stale, unavailable and malformed GitHub responses.
