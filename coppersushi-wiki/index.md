# Copper Sushi wiki

## Maps and market prices

- [Critical Elements ⚡️ and Power Flow 🍣](copper-sushi-app.md) — What each map shows, where its data comes from and how to interpret the model. Covers the article embed, hosting, caching, analytics and tests of map rendering and camera movement.
- [The copper plate problem](copper-plate-problem.md) — Why a single price inside a zone can hide congestion. Connects redispatch costs to the case for co-optimisation and locational pricing that motivated the maps.
- [Flow-based market coupling](flow-based-market-coupling.md) — Compares net transfer capacity (NTC) at borders with [power transfer distribution factors (PTDF)](core-day-ahead-capacity-calculation.md#ptdf) and [remaining available margin (RAM)](core-day-ahead-capacity-calculation.md#ram) on lines. Covers auction timing, [price attribution](flow-based-market-coupling.md#attribution) and the limits of nodal optimal power flow.
- [Core day-ahead capacity calculation](core-day-ahead-capacity-calculation.md) — Who decides each of eleven steps from grid forecasts to auction limits? Follow one August 2024 [critical network element with contingency (CNEC)](core-day-ahead-capacity-calculation.md#cnec) through [binding](core-day-ahead-capacity-calculation.md#binding), its [shadow price](core-day-ahead-capacity-calculation.md#shadow-price) and the resulting [price spread](core-day-ahead-capacity-calculation.md#price-spread).

## Reading Joint Allocation Office (JAO) publications

- [Constraint types](jao-constraint-types.md) — How to classify physical assets, country limits, virtual hubs, equality rows and long-term allocations. Audits of published and active rows show where asset metadata leaves the classification uncertain.
- [Virtual hubs and interconnectors](virtual-hub-interconnectors.md) — Maps hub identifiers to interfaces and decomposes prices at their endpoints. Explains why the country spread map excludes these contributions.
- [Country import and export caps](country-import-export-caps.md) — Checks all twelve Core zones against the 2026 inventory. Explains how country outlines represent aggregate limits and [tests Polish price effects](country-import-export-caps.md#poland-validation) against alternative prices where publication permits.
- [Outages and historical gaps](jao-availability.md) — Distinguishes service failures from missing feeds, receipt records and historical alpha values. Covers rate limits, cache use and which responses survive for diagnosis.

## Poland’s export limits and reserves

- [Polish allocation constraints](polish-allocation-constraints.md) — Maps published fields to import and export bounds, reserve context and the map tooltip. A zero export limit allows imports. A published limit need not affect prices.
- [Balancing capacity procurement](polish-balancing-capacity-procurement.md) — Reconciles required and purchased capacity by product, publication version and delivery interval. Separates purchases from activation and examines imbalance prices and incentives during specific episodes.
- [Were the export caps justified?](polish-export-cap-investigation.md) — Compares November 2026 limits with procurement, later reserve plans and public criticism. The [missing evidence](polish-export-cap-investigation.md#missing-evidence) limits conclusions about necessity. Cheaper prices in selected intervals cannot establish protectionist intent.

## Power Flow 🍣 model and validation

- [Copper Sushi 2](sushi-2.md) — Traces the 2025 OpenStreetMap grid through PyPSA-Eur to a solved historical day. Distinguishes the settled model architecture from proposed adjustments using measured load and generation.
- [29 August 2024 backtest](backtest-2024-08-29.md) — Pricing carbon improved the ranking of zonal spreads, but the model still missed congestion locations. The comparison used twelve two-hour snapshots and predates the hourly market-day configuration.
- [Allocating national measurements to nodes](nodal-disaggregation.md) — Explains why PyPSA-Eur switched to a consumption raster for European Union load, where regional measurements can validate it and why locating individual generators remains difficult.
- [PyPSA-Eur sibling checkout](pypsa-eur-sibling.md) — Why a separate clone and pin file suit this workflow. Traces raw inputs to the solved network, including voltage simplification, configuration reuse and fork references.
- [Time zones at the PyPSA boundary](timezone-handling.md) — Why the project requires named time zones even though PyPSA rejects them on snapshots. Explains why those snapshots mean Coordinated Universal Time and rules out performance as the reason.
- [Upstream contributions](upstream-contributions.md) — When to fix a dependency locally and when to contribute upstream. Covers fork rehearsals, PyPSA-Eur contribution requirements and the outstanding dependency issues.
- [Original Dash application](codebase-v1.md) — Maps the three Python modules and their Plotly responsibilities. Traces the 2022 code through its dependency refresh and identifies weaknesses that shaped the successor.

## Price forecasting

- [Forecasting system design](forecasting-system-design.md) — Separate the 11:00 input cutoff from 11:15 delivery and follow one weather edition from receipt to use. Applies the same reasoning to prices, generation and demand.
- [Price forecast product](price-forecasting.md) — Connects the scientific contracts to the forecast viewer, pipeline diagram and daily editions. Explains how to identify a model and inspect the price features behind a prediction.
- [Germany–Luxembourg (DE–LU) forecast contract](price-forecasting/germany-luxembourg.md) — Defines five CatBoost [price quantiles](price-forecasting/evaluation.md#quantiles) per quarter-hour, the 11:00 Berlin input cutoff and the 11:15 delivery deadline. Sets out what evidence would justify [continuing daily operation](price-forecasting/germany-luxembourg.md#continuation).
- [Price, weather and demand sources](price-forecasting/data-sources.md) — Identifies source fields, twelve weather locations and diagnostic records. The [availability audit](price-forecasting/data-sources.md#availability) distinguishes verified publication times from assumptions needed for historical replay.
- [Electricity Maps data access](electricity-maps-api.md) — Covers v4 grid signals, Core-wide price forecasts, missing bid curves, [price recovery from spreads](electricity-maps-api.md#price-spreads) and [receipt timing](electricity-maps-api.md#forecast-price-comparison). The v5 documentation describes [price and load forecasts by issue time](electricity-maps-api.md#forecast-history). Archive depth and access remain unverified.
- [Storage and execution](price-forecasting/forecast-infrastructure.md) — [Edition replay](price-forecasting/forecast-infrastructure.md#edition-replay) distinguishes supplier timestamps from S3 bucket events that confirm when raw and validated writes finished. Collector receipt and downstream use need separate evidence. Covers frozen snapshots for local research and [cloud fitting and daily issuance](price-forecasting/forecast-infrastructure.md#cloud-execution).
- [Evaluation and baseline result](price-forecasting/evaluation.md) — Defines the seasonal reference, monthly replay and [weighted interval score](price-forecasting/evaluation.md#wis). The [price-history model](price-forecasting/evaluation.md#result) improved median accuracy but missed too many outcomes to displace the reference.
- [Operational forecasting](price-forecasting/operational-forecasting.md) — How price revisions, weather arrival and delivery delays affect an issue. Covers ensemble calibration, release comparisons, pipeline triggers and retries when publication fails.
- [Energy-Arena benchmarks](price-forecasting/energy-arena-benchmarks.md) — Compares 11:00 and noon scores and coverage on matching quarters. The timestamp join excludes a trailing observation. Short or undocumented histories limit full-period comparisons.
- [Forecast research index](price-forecasting/research/index.md) — Find frozen experiments, the invalid autumn replay, retrospective reviews and six unselected proposals. Compare Kpler feature ideas with Electricity Maps methods, GridCast releases and battery benchmarks.

## Forecast-evidence

- [Energy-Arena scoring](literature/energy-arena-faq.md) — Identify the submission eligible at each cutoff, how imputation changes the comparison and why the chart prices can differ from official scoring.
- [Eiser participant pipeline](literature/eiser-operational-pipeline.md) — Follow a missing weather run through retries, previous-day and previous-week prices. Check when a fallback supplies only a point.
- [Kpler short-term methodology](literature/kpler-short-term-power-forecasts.md) — Separate daily training from morning revisions and find when per-record publication timestamps begin. Check which edition a reported improvement concerns.
- [Kpler September API additions](literature/kpler-power-api-additions.md) — Choose between a single historical instant and a recurring time of day. Distinguish outage vintages from availability model versions.
- [Kpler November release](literature/kpler-november-power-update.md) — Compare day-ahead revisions, intraday auctions and continuous indices. Find the third-party load history boundary and seasonal update times.
- [WeatherBench-X latency](literature/weatherbench-x-forecast-latency.md) — Why does a customer three hours from midnight need a forecast with a twelve-hour lead under a six-hour delay?
- [GenCast regional wind power](literature/gencast-probabilistic-weather-forecasting.md) — Follow one weather trajectory across wind farms. See what the idealized power reference omits and why regional dependence matters.
- [ECMWF AIFS Single v2](literature/ecmwf-aifs-single-v2.md) — Which scorecard measures the whole upgrade? Check what the common initialization controls and which comparison remains unavailable.
- [MetDesk and NVIDIA Earth-2](literature/nvidia-metdesk-earth-2.md) — Identify where the operational clock starts and how the two-minute hardware benchmark differs from delivery to a trader.

## Market rules and source documents

- [Core methodology, June 2018](literature/core-da-ccm-explanatory-note.md) — The grid operators’ original account of how they calculate and validate capacity. Tracks later amendments and distinguishes changes in the text from verified application dates.
- [Fourth amendment proposal, December 2025](literature/core-da-ccm-fourth-amendment-explanatory-document.md) — Explains the Polish reserve rationale, Irish constraints, generation shifts and proposed changes to long-term allocations. The proposal alone cannot establish when operators applied them.
- [Allocation safeguards, July 2026](literature/core-da-ccm-allocation-constraint-safeguards.md) — Which conditions permit limits, what operators must report about welfare and alternatives, and when transitional provisions expire. The [oversight record](literature/core-da-ccm-allocation-constraint-safeguards.md#oversight) distinguishes national and European responsibilities.
- [European day-ahead inventory, April 2026](literature/sdac-allocation-constraints-2026.md) — Poland alone appears with an aggregate [net position](core-day-ahead-capacity-calculation.md#net-position) limit. Explains why cable ramping and groups of lines belong in separate categories.
- [JAO Core publication handbook](literature/jao-core-publication-handbook.md) — Compares versions 1.8 and 2.2 on fields, timing, country limits and long-term allocation scaling. [Monitoring labels](literature/jao-core-publication-handbook.md#monitoring-labels) explain how the publisher handles renamed receipts.
- [EUPHEMIA public description, December 2025](literature/euphemia-public-description.md) — How the auction combines its welfare objective, order types, network models and price calculation. Identifies which solver settings and regional parameters remain unpublished.
- [TenneT Juraleitung planning report](literature/tennet-juraleitung-section-c-planning-report.md) — Section C establishes that two Altheim–Sittling circuits share one tower route. The [market asset match](jao-constraint-types.md#altheim-sittling) requires a separate register.

## Evidence on Polish trade restrictions

- [Belgian regulator’s first 100 days study](literature/creg-core-market-coupling-first-100-days.md) — Why the regulator challenged structural restrictions in 2022. Its case study did not rerun the auction to estimate the full welfare effect of removing them.
- [European market integration monitoring, November 2026](literature/acer-electricity-market-integration-monitoring-report.md) — Reports how often caps bind and examines regulatory scrutiny. Flags a possible mismatch between the report’s procurement timing assumption and Polish practice.
- [Polish grid operator’s fourth-quarter 2025 simulation](literature/pse-allocation-constraints-q4-2025.md) — Examines surplus and curtailment valuations when both import and export caps are removed. The combined simulation cannot isolate the benefit of an individual export limit.
- [Commercial balancing report, July 2026](literature/pse-commercial-balancing-july-2026.md) — Compares portfolio surpluses and shortages, price exposure and assumed savings. The charts do not connect live reserve dispatch to procurement or test individual caps.
- [Commercial balancing interview, March 2026](literature/pse-stepien-commercial-balancing-podcast.md) — Covers organisational changes, cost pass-through, incentives from a [proposed alpha coefficient](literature/pse-stepien-commercial-balancing-podcast.md#alpha) and claims of upward balancing scarcity on PICASSO. Distinguishes interview claims from verified publication times.

## Agent engineering

- [Shared harness engineering](https://github.com/zoltanmaric/zaprega/blob/dd89adf29e135d9f589167579450064e63fdbc54/zaprega-wiki/harness-engineering.md) — Zaprega’s method for investigating a failure, deciding whether to change tools or instructions and evaluating whether the change helps across projects.
- [Copper Sushi harness evidence](agent-harness-engineering.md) — Separates a hypothetical browser test from observed failures and local trials. Covers review delegation, forecast handoffs and the limits of evidence for project instructions.
- [Design and review decisions](agent-workflow-design.md) — When the `design-first` rule calls for `grill`, a spec or a Goldfish review. Explains the implementation handoff, rule removal and how Copper Sushi adopts shared workflow changes.
- [Rule provenance](rule-provenance.md) — Look up the incident behind an instruction or skill before applying the `ablation` rule. The table connects each rule to the failure it aims to prevent.
- [Original language model wiki pattern](karpathy-llm-wiki.md) — Reference for schema decisions. Describes the separation of raw sources, maintained pages and instructions, plus ingestion, queries, consistency checks, indexing and logging.
- [Wiki log](log.md) — Trace a change in understanding to the dated query, source review or decision that prompted it and follow the link to the owning note.

## Original articles

- [The Copper Plate Must Die, June 2022](raw/the-copper-plate-must-die.md) — The original argument connecting electrification, transmission bottlenecks and market design. Use it for the author’s case for changing how electricity prices reflect location.
- [Copper Sushi and the European grid, August 2022](raw/copper-sushi-power-flow-european-grid.md) — The original map walkthrough explains where the grid data came from, what the simulated flows represent and why congestion matters.
