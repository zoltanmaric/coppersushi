# November 30 price publication evidence

[Daily coverage](by-delivery.csv) and [source evidence for each lag](by-lag.csv) record the historical publication audit. The [price source contract](../../../coppersushi-wiki/price-forecasting/data-sources.md#prices) explains its timing assumptions. The [experiment record](../../../coppersushi-wiki/price-forecasting/research/published-prices.md) reports the benchmark.

The price snapshot covers 40,900 Berlin delivery quarters from October 1, 2025 through November 30, 2026. Its Parquet file holds 200,272 source versions. These versions preserve ENTSO-E updates, SMARD editions, archive receipt evidence and a November 21 JAO spread reconstruction.

## Rebuild the snapshot

Obtain the exact `canonical-source-files.zip` from the retained experiment artifacts. The bundle includes internal market archive receipts. Keep it in private storage.

From the repository root, set `BUNDLE` to the archive path and `SNAPSHOT` to a new output directory. Run with the locked forecast runtime.

```sh
pixi run --locked -e runtime python -m forecasts.evidence.price-publication-20261130.rebuild "$BUNDLE" "$SNAPSHOT"
```

The script verifies the bundle SHA-256, rejects missing quarters or conflicting prices, and validates the reconstructed snapshot with the standard reader. A local rebuild matched both original snapshot files byte for byte.

| Artifact | SHA-256 |
| --- | --- |
| `canonical-source-files.zip` | `43a59d4417e878290f79e3979e34eecf6f770fe305685ebf79864cc5a1b28da5` |
| `manifest.json` | `136ba34c834aa6a712319566e1cae4c8f8d3c375ed612477a7c55a29c9110d8e` |
| `prices.parquet` | `3e0bb62950e153da5ca19b95a4c04a62d60e8dfdf4c0e238385fc58d13e7ad64` |

Snapshot ID `21bfb70f5c856f6257b3879bda566a7934183dd678f0b76b908cea045b92faee`.
