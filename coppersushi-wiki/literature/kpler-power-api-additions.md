# Kpler Power API additions

Maxwell Kahn, Kpler, [8 September 2026 release](https://help.kpler.com/en/articles/16919536-8-september-2026-power-api-additions), sections on point-in-time price forecasts and availability. The application programming interface (API) exposes two different time selections for price forecasts with run dates from 1 May 2024.

| Question | Selector |
| --- | --- |
| What did a price, statistics or scenario query show at one instant? | `asOf` |
| What would a horizon series show at the same time each day? | `asOfTime` |

For fuel-type availability, `asOf` selects outage information while `modelVersion` selects the recalibration. The default `latest` can apply a later model to earlier data. Kpler offers `latest_asof` for the revision live at the chosen time. This option concerns availability only.

The release documents [historical access](../price-forecasting/operational-forecasting.md#price-editions). It gives no evidence that Copper Sushi received any particular edition by its deadline.
