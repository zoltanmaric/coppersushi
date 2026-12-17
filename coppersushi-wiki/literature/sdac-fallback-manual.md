# Single Day-Ahead Coupling Fallback Manual

[EPEX SPOT, version 1.5, applicable 3 November 2026, section 3, page 7](https://www.epexspot.com/sites/default/files/download_center_files/sdac-fallback-manual.pdf#page=7) gives the normal day timeline for Single Day-Ahead Coupling (SDAC).

```mermaid
flowchart LR
  A["12:00<br/>Order books close"] --> B["12:55 at earliest<br/>Preliminary results"]
  B --> C["Around 13:05<br/>Final confirmation"]
```

Final confirmation has no fixed time. The preliminary result sets a lower bound for auction results. The manual gives no separate publication time for aggregated curves on the website. See [day-ahead timing](../flow-based-market-coupling.md#day-ahead-timeline-core-cet).
