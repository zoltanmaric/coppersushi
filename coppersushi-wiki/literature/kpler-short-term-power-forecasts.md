# Kpler short-term power forecasts

Hamza Aourach, Kpler, [Short Term Power Forecasts Methodology](https://help.kpler.com/en/articles/8925114-short-term-power-forecasts-methodology), checked 2026-12-17. The price model section distinguishes daily retraining on expanding history from updates to the same day-ahead forecast.

```mermaid
flowchart LR
  A["Initial midnight run"] --> B["British auction update<br/>about 10:36 CET"]
  B --> C["Swiss auction update<br/>about 11:16 CET"]
```

Kpler gives approximate times in Central European Time (CET). Its file transfer service keeps only the last edition. Its application programming interface exposes past editions via `asOf`. The timing notes date the per-record publication field `updatedAt` to 17 March 2026. Older records return null. Neither a schedule nor a publication timestamp establishes when a customer received a record.

For [price editions](../price-forecasting/operational-forecasting.md#price-editions), the distinction matters at the 11:00 cutoff. Kpler’s reported improvement of up to 10% in mean absolute error concerns the second update versus the initial run. It cannot establish an 11:00 gain. No customer feed was tested.
