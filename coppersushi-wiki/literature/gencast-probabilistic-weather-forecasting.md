# Probabilistic weather forecasting with machine learning

Ilan Price and colleagues, [Nature, 4 December 2024](https://www.nature.com/articles/s41586-024-08252-9). Figure 4 and the regional wind power experiment in Methods test whether GenCast preserves spatial dependence across 5,344 wind farms.

```mermaid
flowchart LR
  A["One weather trajectory"] --> B["10 m wind at each farm"]
  B --> C["Turbine curve × farm capacity"]
  C --> D["Sum power within a region"]
  D --> E["One regional total per trajectory"]
```

The authors score the distribution of totals with the continuous ranked probability score at 120, 240 and 480 km scales. The score is in megawatts, so large fleets can contribute more to the average. The reference uses the same idealized conversion applied to weather analyses. Turbine downtime and grid constraints are outside the experiment. It cannot establish accuracy against metered generation. [Ensemble aggregation](../price-forecasting/operational-forecasting.md#ensemble-aggregation)
