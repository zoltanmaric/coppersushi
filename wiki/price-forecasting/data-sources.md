# Day-ahead forecast data

Data contract for the [price forecast](germany-luxembourg.md). Checks below were completed on 2026-10-01–08. Small scripts and results are in [forecast evidence](../../forecasts/evidence/README.md); downloaded inputs are local under ignored `data/forecasts/`.

The [registered baseline](research/prices-only-baseline.md) uses the price contract. Weather and demand evidence supports deferred experiments.

### Point-in-time

Point-in-time correctness means selecting only the information available at the forecast's issue cutoff. Keep these times distinct, in UTC:

| Time | Meaning |
|---|---|
| Valid/delivery time | When the value applies; it may be in the future for a weather or demand forecast. |
| Source issue/update time | When the source issued this forecast or revision. This establishes public availability only if the source contract supports that interpretation. |
| Retrieval time | When this system obtained this exact version. A later archive download does not prove earlier availability. |

Retain source versions and record whether eligibility is witnessed, supported by documented timing, assumed, or unknown. Do not manufacture a publication timestamp from delivery time or a later download. Preserve the exact eligible version rather than replacing it with the archive's latest value. Apply each source's selection rule below; a newer model run is not a substitute for the specified fixed weather lead.

For live forecasts, the [market archive](../../coppersushi/pipelines/market_data/README.md) must have received, validated and exposed each input by the issue decision, which must be no later than the deadline. Historical replay may use the documented source screens and timing assumptions, but must disclose them. If no version qualifies, report the affected source, dates and quarters. A strict fit or forecast stops there. A future valid time is allowed; future knowledge is not: tomorrow's weather forecast can be used, tomorrow's realised weather cannot.

For a revision marked witnessed, replay requires a receipt at or before the cutoff even if the source reports an earlier update. A first receipt at 11:02 cannot establish availability at 11:00. Documented publication or an explicitly disclosed historical timing assumption can support replay. Live issuance always requires timely retrieval. [Selection contract and tests](../../forecasts/inputs/tests/test_snapshot.py).

### Prices

The frozen training and evaluation contract below uses SMARD. For daily issuance the shared archive selects ENTSO-E first, permits SMARD, and permits JAO spreads with an eligible free-source anchor. It records each input’s edition and rejects conflicting direct prices.

[SMARD's Germany–Luxembourg price feed](https://www.smard.de/app/chart_data/4169/DE/index_quarterhour.json), filter `4169`, provides the weekly quarter-hour series. The diagnostic collector records the exact requests. October 2025–September 2026 contains 35,040 quarter-hours with native market resolution. Attribute Bundesnetzagentur | SMARD.de.

Keep negative prices. Use only auction results already available at forecast issue time. Candidate lags from the diagnostic: the same local-clock quarter 1, 2, 7 and 14 days earlier; previous-day/week mean, minimum and maximum. Publication latency of the public price feed was not independently audited. A Berlin delivery day can contain 92, 96 or 100 quarters.

For a single delivery day, refresh requires every Berlin quarter on the four lag dates (1, 2, 7 and 14 days earlier). A contiguous training refresh requires every quarter throughout its requested window. The November 23, 2026 archive had gaps on November 20 and 21. Neither supplies a feature for November 25 delivery. This separates an irrelevant gap from a missing required price. [Daily refresh regression](../../forecasts/inputs/tests/test_fresh_sources.py) · [Source review](https://github.com/zoltanmaric/coppersushi/pull/320#discussion_r4671411210).

### Weather

Provider: [Open-Meteo Previous Runs](https://open-meteo.com/en/docs/previous-runs-api), German Weather Service `icon_eu`, explicit model selection. Historical and upcoming delivery dates use **the same endpoint and fields**:

```text
https://previous-runs-api.open-meteo.com/v1/forecast
models=icon_eu
hourly=temperature_2m_previous_day2,wind_speed_120m_previous_day2,shortwave_radiation_previous_day2
timezone=UTC
timeformat=unixtime
```

Add latitude/longitude lists and an inclusive UTC `start_date`/`end_date` wide enough to enclose the German local delivery day. Temperature is °C, wind is km/h at 120 metres, radiation is W/m². Hourly weather is repeated over delivery quarters. Radiation timestamps describe the preceding hour: shift them back one hour and fetch the additional ending timestamp.

`previous_day2` is documented as a fixed 48-hour lead for each valid hour. Do not replace it with latest-run weather for live inference or observed/reanalysis weather for training. It provides substantial normal-delivery margin before the preceding-day 11:00 deadline, but original historical publication times have not been recovered. Snapshot actual daily retrieval times before the deadline.

The 2026-10-08 compatibility check returned all 24 aligned October 9 delivery hours for every field at every point, with identical historical/future units, grid coordinates and elevations. The historical year has 8,760 hourly timestamps at each point; temperature is complete, while wind and radiation each lack 95 hours during April 7–11. All 158,112 overlapping field values matched the earlier saved snapshot. The request occurred at 17:39 UTC, so this is not a witnessed pre-11:00 fetch. [Counts](../../forecasts/evidence/weather-compatibility-evidence-20261008/summary.json), [replay script](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/weather-compatibility-evidence-20261008/check.py).

### Locations

Starting coordinates, from the [diagnostic design](../../forecasts/evidence/forecast-bounded-evidence-20261007/design.json):

| Location | Latitude | Longitude |
|---|---:|---:|
| Hamburg | 53.55 | 9.99 |
| Essen | 51.45 | 7.01 |
| Munich | 48.14 | 11.58 |
| Emden | 53.37 | 7.21 |
| Husum | 54.48 | 9.05 |
| Rostock | 54.09 | 12.14 |
| Magdeburg | 52.13 | 11.63 |
| Berlin | 52.52 | 13.41 |
| Leipzig | 51.34 | 12.37 |
| Frankfurt | 50.11 | 8.68 |
| Stuttgart | 48.78 | 9.18 |
| Nuremberg | 49.45 | 11.08 |

All select distinct grid cells. Nearest selected neighbours are about 104–188 km apart. This is broad manual coverage, not generation-capacity weighting; offshore points are absent. More points increase geographical detail but also correlated features. Twelve-location superiority over a larger set has not been tested.

### Demand

Source: ENTSO-E File Library monthly `DayAheadTotalLoadForecast_6.1.B_r3` extracts. Use **Germany country `10Y1001A1001A83F`**, not Germany–Luxembourg zone `10Y1001A1001A82H`. This is a country-demand feature for a zonal-price target, not a claim that the areas are identical. The [extract schema](https://transparencyplatform.zendesk.com/hc/en-us/articles/36492900251281-DayAheadTotalLoadForecast-6-1-B-r3) includes `DateTime(UTC)`, `UpdateTime(UTC)`, `TotalLoad[MW]`, `AreaCode` and `ResolutionCode`. Login is needed for the [File Library](https://transparencyplatform.zendesk.com/hc/en-us/articles/35960137882129-File-Library-Guide).

For each delivery date, compute the preceding date's **11:00 Europe/Berlin**, then convert to UTC. A value is usable only when it exists and `UpdateTime(UTC)` is no later than that cutoff. A later update does not reveal its earlier value. This screen is conditional on the timestamp's meaning; it is not a complete audit of original public availability.

Full-year result: 35,040 country values, no duplicate/missing target rows; 28,224 (80.55%) pass the screen. All 71 affected days fail for the entire day: October 1–November 11, then 29 later dates. From November 12, 294/323 days pass (91.03%). The four control-area series cannot repair any country gap under the same screen. [Audit](https://github.com/zoltanmaric/coppersushi/blob/155627ea6a8cc2bf542a48fea7aad59253f59de6/forecasts/evidence/demand-recovery-evidence-20261008/audit.py), [summary](../../forecasts/evidence/demand-recovery-evidence-20261008/summary.json), [daily counts](../../forecasts/evidence/demand-recovery-evidence-20261008/daily-coverage.csv).

Bounded attempts through documented requests, legacy exports, an Amprion CSV and signed-in value history did not recover usable earlier versions for the checked problematic samples. This is not proof that no earlier version exists. New full-input fits require eligible country demand for their training history. Compare any proposed recovery against the source, geography, units and issue cutoff.

On 2026-11-23, a signed-in audit checked all 57 training dates whose country extract missed the cutoff. The site's read-only detail and history requests returned all four German control areas’ pre-cutoff values for every quarter on seven delivery dates: December 10, 2025, and January 1, 3, 6, 7 and April 4, 28, 2026. The 672 sums agreed with the later country extract within 0.014 MW. These are reconstructions from timestamped inputs. The original country publication time remains unverified. For the other 50 days, at least one quarter lacked a pre-cutoff component in visible history. Older records may reflect the platform migration; a later retained timestamp alone cannot show that an operator submitted late. [ENTSO-E load table](https://transparency.entsoe.eu/load/total/dayAhead) · [Value History guide](https://transparencyplatform.zendesk.com/hc/en-us/articles/33729752039441-Value-details-and-value-history)

The same check for October 9, 2026 found just one 50Hertz version for 00:00–00:15 UTC, updated October 8 at 09:05 UTC, five minutes after cutoff. For the September 1 control, all four areas had values by 08:05 UTC on August 31.

The [daily timing record](../../forecasts/evidence/demand-timing-20261123.csv) covers 406 Berlin delivery days from October 15, 2025 through November 24, 2026. It gives the first retained country update after the deadline, its delay in seconds, and the time the last required quarter was ready. Retained revisions establish an upper bound on the original publication time. The four-area route uses the visible version history where inspected and retained area updates elsewhere. The timestamp for a checked late component only bounds the full curve from below. Each cutoff column identifies which complete curve could be used under these timing assumptions. Of 351 training days, 301 pass at 11:00, 307 at 11:15, 308 at 11:30 and 310 at both 11:45 and noon, counting eligible four-area reconstructions. These are demand coverage figures. The research issue deadline remains 11:00.

At 11:00, the first 28 training days (October 15 through November 11, 2025) all lack a verified complete demand curve. This leaves 50 of 78 candidate days for the January fit before other input checks. Of the 273 January–September evaluation days, 251 pass the demand screen. March accounts for nine of the 22 excluded dates, including March 24–29, and September accounts for five. Paired scores on eligible days therefore describe a different mix of dates from the full evaluation window.

Preserve unavailable demand as missing in the input evidence. The historical baseline used a missing-value indicator; its scores describe that policy. In daily operation, save the forecast actually retrieved before the cutoff; later revisions must not overwrite that input snapshot.

On November 23, 2026 the [Telescope public catalog](https://telescope.energy/api/v2/public/products/total-load-de) listed German 15-minute load in MW with published history beginning October 15, 2026. Its [as-of endpoint](https://telescope.energy/docs/en/consume-forecasts/historical-data) selects releases by decision time. That archive begins after the baseline training window. [Montel EQ](https://app.energyquantified.com/api/docs/) supports forecast instances filtered by issue time. Historical German load coverage and actual release times for the required dates remain unverified. [SMARD](https://www.smard.de/page/en/wiki-article/5884/206318/forecast-data) gets its aggregated load forecasts from the four German system operators through ENTSO-E and describes later updates. The [SMARD chart file covering October 9, 2026](https://www.smard.de/app/chart_data/411/DE/411_DE_quarterhour_1791151200000.json) returned pairs of delivery time and value. Its file-level creation time was October 10 at 08:01 UTC. The file cannot establish what SMARD held at the October 8 cutoff; access to an earlier snapshot remains unverified.

### Renewable-generation

On November 30, 2026 the [German generation experiment](research/german-renewable-generation.md#outcome) screened every physical quarter from October 14, 2025 through September 30, 2026. The twelve 14.1.D extracts contain separate day-ahead, intraday and current MW columns with one retained row update time. None of the 439,296 country and control-area rows for solar, onshore wind or offshore wind had an update at or before D−1 11:00 Berlin. This measures the coverage of recoverable editions in those files. It does not date the original forecast. ENTSO-E defines the fixed day-ahead observation at 18:00. 50Hertz describes producing its wind forecast at 09:00 and publishing it at 18:00. [Extract schema](https://transparencyplatform.zendesk.com/hc/en-us/articles/36495298181649-GenerationForecastsForWindAndSolar-14-1-D-r3) · [14.1.D product](https://transparencyplatform.zendesk.com/hc/en-us/articles/16648445340180-Generation-Forecasts-for-Wind-and-Solar-14-1-D) · [50Hertz publication](https://www.50hertz.com/en/Transparency/GridData/Productiongridfeed-in/Windpower) · [Monthly extract identities](../../forecasts/evidence/german-renewables/sources.csv)

Registered-user Value History confirmed the training gap on October 15, 2025. The audit matched the signed-in identity and reproduced two previously archived Amprion load revisions as a positive control. It then checked day-ahead and current editions for Germany and 50Hertz at local midnight for onshore and offshore wind and at noon for solar. All 12 distinct source revisions for those October quarters carry the October 23 platform migration date. The same check on April 28, 2026 found 73 distinct revisions, all after cutoff. Counts deduplicate control-area histories also displayed within country totals. One missing quarter on the first training day defeats each full-window generation comparison. The history checks establish what these records retain. Original publication times before the migration remain unknown. [Signed-in audit counts and MLflow run](../../forecasts/evidence/german-renewables/execution.json) · [Value History guide](https://transparencyplatform.zendesk.com/hc/en-us/articles/33729752039441-Value-details-and-value-history) · [Migration dates](https://transparencyplatform.zendesk.com/hc/en-us/articles/30195539966865-Migration-of-Transparency-Platform-data-items-to-a-newer-technology)

Rebase returned zero of 96 quarters for each of the three ENTSO-E series at the cutoffs for October 14 and 15, 2025 and September 30, 2026. Removing the cutoff on September 30 returned all 96 in each series. That positive control distinguishes a vintage gap from an invalid request. [October 15 as-of solar request](https://grid.rebase.energy/api/v1/entities/DE/timeseries/production.forecast.solar_generation_forecast.day_ahead/values?provider=entsoe&start=2025-10-14T22%3A00%3A00Z&end=2025-10-15T21%3A45%3A00Z&as_of=2025-10-14T09%3A00%3A00Z)

Energy-Charts returned historical delivery/value curves without an edition selector. Telescope's German wind and solar history starts October 15, 2026. Electricity Maps v5 supports an as-of selector, but the first training issue exceeded its 365-day history limit and within-retention probes lacked access to the German forecast history. None supplied the registered window. [Energy-Charts API](https://api.energy-charts.info/openapi.json) · [Telescope wind](https://telescope.energy/forecasts/wind-generation-de) · [Telescope solar](https://telescope.energy/forecasts/solar-generation-de) · [Electricity Maps past forecasts](https://app.electricitymaps.com/docs/reference/power/generation/forecasts/past)

### Availability

The historical inputs do not establish a fully verified 11:00 replay. Weather publication times and price-feed latency are unaudited; the demand update-time screen depends on the timestamp's meaning. Reports must distinguish documented timing assumptions from witnessed availability. A proposed next check is to save inputs retrieved before 11:00 while the historical experiment is built.

A rejected demand value does not prove that no forecast was available on time: a later revision may have replaced it in the archive. The missing-demand indicator can therefore reflect archive behaviour or a calendar period. Using identical missing-value code in replay and daily operation does not remove that difference. The [feature comparisons](evaluation.md#controls) measure whether demand helps under this historical screen; they do not prove that the same gain will hold live.

### Diagnostics

The October 7 point-model experiment evaluated 126 days, June–October 5, with expanding monthly training and three seeds. Average absolute error was €24.24/MWh for fixed-lead weather versus €24.07 for preceding-morning weather: 0.68%, inconsistent across seeds, with every paired uncertainty interval including zero. In the one-seed matched comparison, twelve versus three locations reduced error 6.1% with older weather and 4.8% with fresher weather. [Results](../../forecasts/evidence/forecast-bounded-evidence-20261007/measurement.json), [averages](../../forecasts/evidence/forecast-bounded-evidence-20261007/aggregate.json).

Limits: no winter evaluation; August–September had already been inspected; point forecasts and absolute-error training, not the agreed quantile model. Complete-day filtering removed weather/clock-lag gaps; its bootstrap could bridge the missing June 12. Those choices are historical experiment details, **not** the new [all-date evaluation contract](evaluation.md). For the separate quantile baseline, see the [registered result](evaluation.md#result).
