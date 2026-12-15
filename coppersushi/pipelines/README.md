# Data pipelines

[Product](../README.md) · [Power Flow](powerflow/README.md) · [Critical Elements](cnec/README.md) · [Grid](grid/README.md)

Owns Python calculations, typed external contracts and dataset materialization.
Power Flow preparation is deliberately rebuilt from solved networks. Critical Elements
fetches and publishes a complete market day on a schedule. Grid preparation supplies
located elements and geography to the daily job. Cadence is behavior, not a folder layer.

Each feature keeps its models and calculations with its external I/O under
`data_sources/`. Shared time types and data models remain at this level; shared storage,
configuration and credentials access live in `data_sources/`. A shared helper needs
actual callers in multiple features. No request-serving application is required for
published map data.

## Ingestion timing

Start each scheduled feed at its earliest plausible release time, based on publisher
guidance or observed availability. Collect each input as soon as it can arrive,
even if another input is due later.

Retry missing or incomplete records every 15 minutes by default. Respect publisher
rate limits and cooldowns. Keep retrying while recovery is possible. Report gaps
at the deadline and mark any records that expire without recovery as failed.

## Shared inputs and checks

The [market data archive](market_data/README.md) stores publisher poll receipts and raw responses.

Grid and Critical Elements share [JAO publications and constraint normalization](jao/).
[Runtime preparation](preparation/data_sources/runtime_data.py) assembles inputs across all three pipelines.
Run `pixi run --locked component-imports` to check for circular dependencies between sibling components at every package level.

Tests sit beside source; fixtures live in the owning component’s `testdata/`. Run the root Pixi test
and typecheck tasks. Update this overview and the owning feature README when changing
responsibility or a publication boundary.
