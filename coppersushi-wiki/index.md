# Wiki Index

## Concepts

- [LLM wiki pattern](karpathy-llm-wiki.md) — original reference for schema changes

- [polish-allocation-constraints.md](polish-allocation-constraints.md) — Polish cap sources, bounds, map selection and reserve context
- [polish-balancing-capacity-procurement.md](polish-balancing-capacity-procurement.md) — required and basic purchased MW, source fields, publication versions and time alignment
- [polish-export-cap-investigation.md](polish-export-cap-investigation.md) — interval-level investigation of Polish export caps, reserve evidence and the protectionism hypothesis
- [virtual-hub-interconnectors.md](virtual-hub-interconnectors.md) — interface mapping, endpoint-price decomposition and deliberate exclusion from the country-spread map
- [jao-constraint-types.md](jao-constraint-types.md) — row classification across physical assets, country caps, virtual hubs, equality and LTA constraints, with verified metadata gaps
- [country-import-export-caps.md](country-import-export-caps.md) — all-Core country-cap coverage, price effects, Polish alternative-price evidence and publication gaps
- [copper-plate-problem.md](copper-plate-problem.md) — the EU market-design argument motivating this project (copper plate, redispatch, co-optimisation, locational pricing)
- [flow-based-market-coupling.md](flow-based-market-coupling.md) — how cross-zonal capacity reaches the day-ahead market: NTC pipes versus Core's flow-based CNEC constraints, PTDF, RAM, shadow prices, price attribution, and what a nodal OPF does and does not reproduce
- [core-day-ahead-capacity-calculation.md](core-day-ahead-capacity-calculation.md) — how the August 2024 Core process turned grid models into auction constraints: actor map, vocabulary, one binding row carried through to its shadow price and zonal spread, the eleven-step chain and decision rights
- [agent-workflow-design.md](agent-workflow-design.md) — Copper Sushi decisions behind the `design-first` and `ablation` rules and the grill/spec/goldfish skills
- [rule-provenance.md](rule-provenance.md) — the observed stumble behind each `AGENTS.md` rule and skill line; the `ablation` rule's lookup table
- [nodal-disaggregation.md](nodal-disaggregation.md) — survey: splitting measured national load and generation into per-node injections; what superseded PyPSA-Eur's approach
- [upstream-contributions.md](upstream-contributions.md) — how we contribute upstream (fork rehearsal, PyPSA-Eur's rules) and the ledger of dependency bugs we need fixed
- [timezone-handling.md](timezone-handling.md) — the `explicit-timezones` convention, its rationale, and the PyPSA naive-UTC boundary

## Agent engineering

**Start here:** [Shared harness engineering](https://github.com/zoltanmaric/zaprega/blob/8e224228fe1a710bdf30ea8b08f472ce7d9245d3/zaprega-wiki/harness-engineering.md) for tool design and evaluation, and [Copper Sushi harness evidence](agent-harness-engineering.md) for local trials and their limits.

## Price forecasting

**Start here:** [Forecasting system design principles](forecasting-system-design.md#principles) for prices, weather, generation and demand.

- [Electricity Maps forecasting](price-forecasting/research/electricity-maps-forecasting.md) — [GridCast releases](price-forecasting/research/electricity-maps-gridcast-sources.md), [engine, talks and benchmarks](price-forecasting/research/electricity-maps-forecast-engine-sources.md)
- [Kpler day-ahead forecast features](price-forecasting/research/kpler-day-ahead-features.md) — methodology, related releases and ranked DE–LU experiments
- [Research index](price-forecasting/research/index.md) — proposal status, relationships, recommendation and links to retrospective evidence

- [price-forecasting.md](price-forecasting.md) — independent forecast product, canonical frontend explanation and scientific contracts
- [price-forecasting/forecast-infrastructure.md](price-forecasting/forecast-infrastructure.md) — S3 snapshots, local research execution, AWS fitting and daily issue evidence
- [price-forecasting/germany-luxembourg.md](price-forecasting/germany-luxembourg.md) — independent Germany–Luxembourg quarter-hour forecast: agreed CatBoost quantiles, features, issue deadline and operating contract
- [price-forecasting/data-sources.md](price-forecasting/data-sources.md) — verified price, weather and demand contracts, twelve locations, timing gaps and diagnostic evidence
- [price-forecasting/evaluation.md](price-forecasting/evaluation.md) — five quantiles, chronological comparisons and first baseline results with calibration limits
- [price-forecasting/operational-forecasting.md](price-forecasting/operational-forecasting.md) — Energy-Arena first, then price revisions, weather arrival, ensemble calibration and release decisions
- [price-forecasting/energy-arena-benchmarks.md](price-forecasting/energy-arena-benchmarks.md) — matched 11:00 and noon scores, interval coverage and verified participant histories

## Entities

- [jao-availability.md](jao-availability.md) — JAO outages, historical alpha/receipt gaps, rate limits, cache and response retention

- [sushi-2.md](sushi-2.md) — Copper Sushi 2: optimal power flow on the 2025 OSM grid via PyPSA-Eur as of 2026; architecture
- [electricity-maps-api.md](electricity-maps-api.md) — Electricity Maps' v4 grid and market signals, this project's Core-wide price-forecast access, and why the data is not a bid curve
- [backtest-2024-08-29.md](backtest-2024-08-29.md) — one solved day scored against JAO's binding CNECs and settled prices: what each config change bought, and what to fix next
- [pypsa-eur-sibling.md](pypsa-eur-sibling.md) — PyPSA-Eur as a pinned sibling checkout: why not a submodule, fork refs and rules, the 2026-09-02 refresh record
- [copper-sushi-app.md](copper-sushi-app.md) — the 2024 OPF, staged article embed, CNEC price-influence map, model caveats, map-renderer tradeoffs, native-camera evidence and hosting direction
- [codebase-v1.md](codebase-v1.md) — v1 architecture, known weaknesses (v2 targets), lineage 2022→2026

## Literature (one digest per authoritative document, link only)
- [literature/kedro-mlflow-datasets.md](literature/kedro-mlflow-datasets.md) — artifact logging on catalog saves
- [literature/kedro-docker-release.md](literature/kedro-docker-release.md) — image pipeline selection and dependency inputs
- [literature/kedro-azureml-pipeline-package.md](literature/kedro-azureml-pipeline-package.md) — named jobs and graph translation
- [literature/pse-stepien-commercial-balancing-podcast.md](literature/pse-stepien-commercial-balancing-podcast.md) — full March interview transcript: organisational adaptation, cost pass-through, predictable alpha incentive and upward PICASSO scarcity claim
- [literature/pse-commercial-balancing-july-2026.md](literature/pse-commercial-balancing-july-2026.md) — full-report review: portfolio imbalances, surplus versus shortage, assumed financial savings and limits for export-cap justification
- [literature/acer-electricity-market-integration-monitoring-report.md](literature/acer-electricity-market-integration-monitoring-report.md) — 2026 monitoring: binding-cap frequency, regulatory scrutiny and an apparent outdated pre-auction procurement premise
- [literature/pse-allocation-constraints-q4-2025.md](literature/pse-allocation-constraints-q4-2025.md) — extracted quarterly simulation, security valuations and limits of the counterfactual
- [literature/core-da-ccm-allocation-constraint-safeguards.md](literature/core-da-ccm-allocation-constraint-safeguards.md) — binding conditions, welfare reporting, alternatives and transitional deadlines
- [literature/creg-core-market-coupling-first-100-days.md](literature/creg-core-market-coupling-first-100-days.md) — Belgian regulator’s 2022 critique of structural trade restrictions
- [literature/core-da-ccm-fourth-amendment-explanatory-document.md](literature/core-da-ccm-fourth-amendment-explanatory-document.md) — fourth-amendment proposal: Polish reserve rationale, Irish constraints and methodology changes
- [literature/sdac-allocation-constraints-2026.md](literature/sdac-allocation-constraints-2026.md) — April 2026 Europe-wide inventory: Poland alone has an aggregate net-position cap; cable ramping and line sets are separate
- [literature/core-da-ccm-explanatory-note.md](literature/core-da-ccm-explanatory-note.md) — Core TSOs' explanatory note on the flow-based capacity calculation methodology, June 2018, with what the amendments changed
- [literature/jao-core-publication-handbook.md](literature/jao-core-publication-handbook.md) — JAO's Core publication handbook v1.8 and v2.2: columns, publication times, country caps and FB/LTA scaling
- [literature/euphemia-public-description.md](literature/euphemia-public-description.md) — the NEMOs' EUPHEMIA public description, Dec 2025: objective, network models, order types, algorithm

## Raw sources (immutable)
- [raw/the-copper-plate-must-die.md](raw/the-copper-plate-must-die.md) — blog post, Jun 2022
- [raw/copper-sushi-power-flow-european-grid.md](raw/copper-sushi-power-flow-european-grid.md) — blog post, Aug 2022
