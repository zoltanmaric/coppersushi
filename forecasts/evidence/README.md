# Forecast diagnostic evidence

Includes the October 2026 source investigations and the [November demand-timing audit](demand-timing-20261123.csv). [Data findings](../../coppersushi-wiki/price-forecasting/data-sources.md) explain their scope.

This folder contains historical experiment designs and JSON/CSV results. For maintained inputs and baseline checks, see the [forecast setup](../README.md).

## Historical reproduction

The scripts are preserved at revision `155627ea6a8cc2bf542a48fea7aad59253f59de6`:

- [Price/weather collection](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/forecast-bounded-evidence-20261007/collect.py).
- [Point-model measurement](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/forecast-bounded-evidence-20261007/measure.py).
- [Demand timing audit](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/demand-recovery-evidence-20261008/audit.py).
- [Weather compatibility check](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/weather-compatibility-evidence-20261008/check.py).

Historical reproduction: [instructions](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/README.md) and [payload manifest](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/payload-manifest.json). Downloaded inputs remain outside Git; a source re-download can differ from the recorded archive.

## Rebuild the November benchmark snapshot

From the repository root, use the profile and research bucket from [local model evaluation](../README.md#local-model-evaluation). Download the registered manifest and its raw ZIP into an empty directory. The ZIP holds the original SMARD payloads, both November 21 responses and their digest and retrieval-time receipts.

```sh
snapshot_id=$(jq -er '.snapshot_id' forecasts/run-config.json)
rebuild_dir=$(mktemp -d)
mkdir -p "$rebuild_dir/raw/inputs"
aws --profile "$AWS_PROFILE" --region eu-west-1 s3 cp "s3://$FORECAST_INPUT_BUCKET/snapshots/$snapshot_id/manifest.json" "$rebuild_dir/manifest.json"
raw_key=$(jq -er '.raw.prices.key' "$rebuild_dir/manifest.json")
aws --profile "$AWS_PROFILE" --region eu-west-1 s3 cp "s3://$FORECAST_INPUT_BUCKET/$raw_key" "$rebuild_dir/raw/inputs/prices.zip"
pixi run --locked -e runtime python -m forecasts.evidence.november-price-benchmark.snapshot "$rebuild_dir/raw" "$rebuild_dir/manifest.json" "$snapshot_id" "$rebuild_dir/rebuilt"
```

The builder regenerates the price table and retrieval metadata from the archived ZIP. It preserves the original collection revision and dirty flag from the manifest, recalculates the snapshot ID and requires byte-identical manifest contents before publishing the rebuilt directory.
