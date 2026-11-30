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

## German generation editions

The [WIS experiment](../../wiki/price-forecasting/research/german-renewable-generation.md#outcome) records the decision. The retained local MLflow store uses `FORECAST_DATA_ROOT=$HOME/.local/share/coppersushi/forecast-research/german-renewables`. Its MLflow parent holds the twelve File Library monthly ZIPs under `sources/fms`, acquisition receipts, the retained German rows and per-quarter coverage. The linked registered-user recovery run holds private Value History bodies and request receipts under `value-history/`, and the matched load control, sampling code and validator under `verification/`. Run from the repository root with the accepted price runtime. Each ZIP under `$EDITION_ARCHIVE` is named as in [sources.csv](german-renewables/sources.csv) with an additional `.zip` suffix.

```sh
PYTHONPATH=. python forecasts/evidence/german-renewables/audit.py "$EDITION_ARCHIVE" "$COVERAGE_OUTPUT"
PYTHONPATH=. python forecasts/evidence/german-renewables/control.py "$BASELINE_SNAPSHOT" "$ACCEPTED_RUN" "$CONTROL_OUTPUT"
```

The audit verifies the uncompressed payloads, then checks the German country and control-area routes. The control verifies the saved models, rebuilds the price features and reference, and requires exact agreement with the archived predictions and truth before scoring.
