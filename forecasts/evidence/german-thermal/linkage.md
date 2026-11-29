# Outage-to-capacity linkage

[Audit results](linkage-summary.json) include input hashes, affected Berlin delivery dates and counts of distinct quarters. The File Library audit combines the DE–LU area and Germany's four control areas. Plant findings require the exact asset EIC and unit level in a German control-area notice or registry entry. The combined area count and REST samples are diagnostics. They do not define the German fuel fleet.

Run against the captured File Library and REST payloads with Python 3.11 or later.

```sh
python3 forecasts/evidence/german-thermal/linkage.py "$thermal_receipts" "$per_production_csv"
```

The receipts directory holds the captured single-member monthly `fms-YYYY_MM` ZIPs, `fms-fleet` (ProductionAndGenerationUnits_r3.1), and the six `rest-A77-*` and `rest-A80-*` samples named in the result. The second argument is the extracted InstalledGenerationCapacityPerProductionUnit_14.1.B_r3.1 CSV. The script writes JSON to standard output.

- The latest candidate notice uses the reported version publication timestamp and event ID, with the preceding day's 11:00 cutoff applied before the interval filter. Counts are conditional on the captured notices and their reported timestamps. They do not establish publication history completeness.
- [14.1.B](https://transparencyplatform.zendesk.com/hc/en-us/articles/16648452972180-Installed-Capacity-Per-Production-Unit-14-1-B) covers net production units of 100 MW or more. Generation units can be children of a production unit. The audit checks both asset levels using the hierarchy extract and also checks plant-level notices against the standalone per-production-unit extract. A validity interval and commissioned status can identify a candidate rating. The captured edition's update times, 29 November 2026, cannot establish that rating at any of the registered cutoffs. The commissioned-match count also includes zero-MW notices for units the later registry lists as decommissioned.
- Some notices identify one German asset but set different caps during the same interval. The same-asset cap is the lower value. At HKW West, a plant-level limit and one of its generation-unit limits also overlap. Using the later registry only for illustration, the two caps imply reductions of 100.4 and 110.3 MW. The smallest plant reduction consistent with both is 110.3 MW. Adding the reductions gives 210.7 MW and assumes separate underlying losses. [15.1 outage definitions](https://transparencyplatform.zendesk.com/hc/en-us/articles/16652173943828-Planned-Unavailability-Changes-in-Actual-Availability-of-Generation-Production-Units-15-1-A-15-1-B-15-1-C-15-1-D)
- The monthly File Library outage files report available MW and omit nominal MW. The A80 REST sample includes nominal MW. Fuel still differs across the two extracts on 15 of 250 matched target-fuel series. For the same revision and generation-unit EIC at HKW Tiefstack, XML labels the series hard coal. The File Library and generation-unit field in the registry label it gas, and the registry labels its parent hard coal.
