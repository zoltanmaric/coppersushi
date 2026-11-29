# Forecast diagnostic evidence

Includes the October 2026 source investigations and the [November demand-timing audit](demand-timing-20261123.csv). [Data findings](../../wiki/price-forecasting/data-sources.md) explain their scope.

This folder contains historical experiment designs and JSON/CSV results. For maintained inputs and baseline checks, see the [forecast setup](../README.md).

## Historical reproduction

The scripts are preserved at revision `155627ea6a8cc2bf542a48fea7aad59253f59de6`:

- [Price/weather collection](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/forecast-bounded-evidence-20261007/collect.py).
- [Point-model measurement](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/forecast-bounded-evidence-20261007/measure.py).
- [Demand timing audit](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/demand-recovery-evidence-20261008/audit.py).
- [Weather compatibility check](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/weather-compatibility-evidence-20261008/check.py).

Historical reproduction: [instructions](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/README.md) and [payload manifest](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/payload-manifest.json). Downloaded inputs remain outside Git; a source re-download can differ from the recorded archive.

## Rolling interval calibration

Replay the [frozen DE–LU interval experiment](../../wiki/price-forecasting/research/interval-calibration.md) from the repository root. Point `ARCHIVE` at the accepted forecast store containing the run and reproduction named in [the baseline receipt](../reports/evaluation.json), and its verified `loaded-snapshot/`. The recorded execution uses a persistent [forecast data root](../execution/README.md#run-and-reproduce) outside temporary checkouts. Set the same root to inspect it in MLflow or to retain another replay. Its result artifacts include daily offsets, paired quarter forecasts and monthly scores.

```sh
export FORECAST_DATA_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/coppersushi/forecast-research"
pixi run --locked -e runtime python -m forecasts.evidence.rolling_calibration.run --archive-root "$ARCHIVE"
pixi run --locked -e runtime python -m unittest forecasts.evidence.rolling_calibration.test_replay
```
