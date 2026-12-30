# Handle forecast latency

WeatherBench-X authors, [latency tutorial](https://weatherbench-x.readthedocs.io/en/latest/how_to/forecast_latency.html), undated online edition checked 2026-12-17. The worked example uses a high-resolution forecast and a fixed six-hour publication delay. All times below are in Coordinated Universal Time.

```mermaid
flowchart LR
  A["1 Jan 2020, 12:00 run"] -->|6 hours| B["18:00 assumed release"]
  B --> C["21:00 request"]
  C -->|3 hours| D["2 Jan, 00:00 target"]
  A -->|12 hours on file| D
```

The example output identifies the noon run and a 12-hour lead. The query has only three hours left until midnight. Keeping the target fixed explains why the lead on file changes. The example supplies no observed receipt times. [Weather availability](../price-forecasting/operational-forecasting.md#weather-availability)
