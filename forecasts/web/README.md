# Forecasts

[Forecast overview](../README.md) · [Tracked execution](../execution/README.md)

To read the computation in a fresh checkout, open the [stage and connection definitions](pipeline.json). To explore them with results, export a saved run from the repository root. The exporter reads the run’s latest decision from its MLflow store. Set `FORECAST_DATA_ROOT` to the directory containing `tracking/` when that store lives outside the default data root.

```sh
pixi run --locked python -m forecasts.explain --run data/forecasts/runs/RUN_ID --output data/forecasts/explainers/RUN_ID
```

Open the exported `index.html` in a browser. Keep it with the adjacent scripts, styles and `data.js` for offline use. Choose a new directory for each export. Re-export after a review decision changes.

The viewer shows individual delivery days, model and reference quantiles, full-period and monthly scores, and run provenance. **How it works** owns the forecast architecture. Edit its stages and explanations in [pipeline.json](pipeline.json). The [exporter](explain.py) verifies consumed artifact hashes and reconciles scores against predictions. When a linked wiki page changes, review the narrative and update [sources.json](sources.json). The forecast CI suite checks each recorded SHA-256 against the wiki file and its committed bytes using the export validator.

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

## Worked transformation example

**How it works** follows two August 31 training quarters and two September 30 forecast quarters from the registered backtest. Scroll the graph from source data through training and inference. Rounded nodes explain transformations. Rectangular nodes show the data, including JSON excerpts, tables and model arrays. The example uses its final scored day and the monthly fit that produced those predictions. Rebuild the offline sample from the registered run, its loaded snapshot directory and the original SMARD ZIP.

```sh
pixi run --locked python -m forecasts.web.worked_example "$BASELINE_RUN" "$SNAPSHOT" "$PRICE_ZIP" > /tmp/worked-example.json
```

Inspect the result, replace `forecasts/web/worked-example.json` and export the Observatory.
