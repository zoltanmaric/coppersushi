# German thermal availability evidence

[Execution receipts](executions.json) · [Decision and scores](../../../wiki/price-forecasting/research/german-thermal-availability.md#result) · [Notice requests, retrieval times and hashes](notice-source-probes.json) · [Unit linkage and coverage](linkage.md)

The thermal MLflow run archives the captured source bytes in `inputs/thermal-editions.zip`. Extract it to obtain `fleet/` and `outages/`. The MaStR XML members retain each edition date in their filenames. The fleet audit uses Germany, in-service operating status, fuel and net rated electric power in kW. The source is the Bundesnetzagentur Marktstammdatenregister, editions 1 October 2025 and 1 January, April and July 2026, licence dl-de/by-2-0. The calculations convert kW to MW.

Run the evidence scripts from the checkout root with Python 3.11 or later. The control replay requires the accepted run’s locked runtime, archive directory and verified snapshot.

```sh
python3 forecasts/evidence/german-thermal/fleet.py "$editions/fleet"
python3 forecasts/evidence/german-thermal/linkage.py "$editions/outages" "$editions/fleet/InstalledGenerationCapacityPerProductionUnit_14.1.B_r3.1.csv"
python3 forecasts/evidence/german-thermal/eex_case.py "$editions/outages/eex-origin-concerned-2026-07" "$editions/outages/eex-origin-reported-2026-07"
PYTHONPATH="$PWD" "$runtime_python" -s forecasts/evidence/german-thermal/control.py --archive "$accepted_run" --snapshot "$baseline_snapshot" --output "$new_directory"
```

The EEX drilldown uses both July date filters. It selects the highest eligible revision of each event before testing overlap. The reported unavailable MW sum is a cross-check at the specified instant. Applying this arithmetic to other plants would require checking their reporting and fleet boundaries.
