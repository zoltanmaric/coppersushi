# Implementation of AIFS Single v2

The European Centre for Medium-Range Weather Forecasts upgraded its Artificial Intelligence Forecasting System (AIFS) on the 06:00 Coordinated Universal Time run of 12 May 2026. [Implementation note](https://confluence.ecmwf.int/spaces/FCST/pages/620418870/Implementation+of+AIFS+Single+v2), Milana Vuckovic, updated by Tim Hewson on 13 May 2026.

The note describes two January–March 2026 scorecards. The initial conditions came from different cycles of the Integrated Forecasting System.

```mermaid
flowchart LR
  A["v1.1 with 49r1"] --> C["Whole release comparison"]
  B["v2 with 50r1"] --> C
  B --> D["Model comparison on 50r1"]
  E["v1.1 with 50r1"] --> D
```

The second comparison holds initialization fixed. It leaves open how v2 would compare on 49r1. This digest uses the scorecard descriptions only. It reports no independent estimate of skill. [Release comparisons](../price-forecasting/operational-forecasting.md#release-comparisons)
