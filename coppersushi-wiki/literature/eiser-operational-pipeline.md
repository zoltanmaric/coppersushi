# An open operational forecasting pipeline for day-ahead electricity prices

GitMoritzraab, [participant README at fd07ebac](https://github.com/GitMoritzraab/Operational-Forecasting-Pipeline-for-Day-Ahead-Electricity-Prices/blob/fd07ebacc51ad42c1e6ba32a47fc4a727c969bc3/README.md#running-the-complete-daily-pipeline), operational pipeline and scheduling sections. The suggested schedule runs the fundamentals model around 10:30 and a model using only early auction prices around 11:15. It describes possible inputs at two cutoffs. The schedule alone cannot identify the model behind a specific submission.

```mermaid
flowchart TD
  A["06 UTC weather still unavailable after retries"] --> B{"Complete previous day?"}
  B -->|Yes| C["Use previous day"]
  B -->|No| D{"Complete day one week earlier?"}
  D -->|No| E["No fallback submission"]
  D -->|Yes| F["Use previous week"]
  C --> G{"At least 14 complete calibration days?"}
  F --> G
  G -->|Yes| H["Point and probabilistic fallback"]
  G -->|No| I["Point only"]
```

This fallback applies to the fundamentals model when the 06:00 Coordinated Universal Time (UTC) ICON-D2 weather input remains unavailable. It reuses the price for the same quarter. Quantiles draw on residuals from the previous 60 calendar days.

Fallback submissions leave receipts but stay outside the primary model’s score and calibration histories. For [service performance](../price-forecasting/operational-forecasting.md#service-performance), a point-only receipt cannot establish delivery of the requested quantiles. The participant pipeline was not run.
