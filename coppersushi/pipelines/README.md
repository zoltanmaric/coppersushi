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

Use [interval alignment](interval_alignment.py) to match observations to an ordered UTC delivery grid. [MarketDay](market_day.py) supplies the grid for a market day. The [Observatory series](forecast_series.py) carries forecast curves and observed prices for display.

The [market data archive](market_data/README.md) stores publisher poll receipts and raw responses.

Grid and Critical Elements share [JAO publications and constraint normalization](jao/).
[Runtime preparation](preparation/data_sources/runtime_data.py) assembles inputs across all three pipelines.
Run `pixi run --locked component-imports` to check for circular dependencies between sibling components at every package level.

Tests sit beside source; fixtures live in the owning component’s `testdata/`. Run the root Pixi test
and typecheck tasks. Update this overview and the owning feature README when changing
responsibility or a publication boundary.
