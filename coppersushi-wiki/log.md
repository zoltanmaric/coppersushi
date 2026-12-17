# Wiki Log

Append-only chronology of wiki operations (ingests, queries, lints).
Entry format: `## [YYYY-MM-DD] <operation> | <title>`

## [2026-11-05] query | CNEC map renderer and progressive updates

The CNEC controls already use React, while Plotly and Mapbox own map rendering. Independent API responses still refresh Plotly symbol layers; batching reduces redraws but delays progressive display. [Map rendering direction](copper-sushi-app.md) records the observed interaction and rendering constraints for evaluating a replacement.

## [2026-09-10] query | Which way a published row binds

Checked on the 2026-09-11 final domain: `direction` is relative to the publishing TSO's own
`substationFrom`. APG's `Duernrohr 1 - Slavetice 437` and ČEPS's `Slavetice - Durnrohr - V437`
share one EIC and both have DIRECT rows, with PTDFs of opposite sign; TenneT's and APG's rows on
`Pirach - St. Peter 256`, published from the same end, agree. `activeFbConstraints` cannot orient a
row: its `hubFrom`/`hubTo` name the most constrained zone pair, not the element's ends (`Nosovice -
Varin`, a CZ–SK line, is CZ→HU there; every one of the day's 173 rows has two different hubs,
transformers included). Orientation therefore needs each TSO's own ends, kept per EIC and TSO.

## [2026-09-10] query | Electricity Maps' default price resolution

`price-day-ahead/actual` answers hourly unless `temporalGranularity=15_minutes` is asked for, and
its hourly value for a quarter-hourly day is the mean of the four cleared prices. The finding below
that the route "supplied hourly published prices" described that default, not the source's
resolution; the map at app.electricitymaps.com shows the quarter-hours.

## [2026-09-10] query | Active flow-based constraints and published prices

JAO's `activeFbConstraints` response on 2026-09-10 supplied quarter-hourly binding physical rows with
their shadow prices and all twelve Core PTDFs, plus non-spatial external constraints; it does not
require the full final-domain download for the price-influence calculation. Electricity Maps'
`price-day-ahead/actual` route supplied hourly published prices for all twelve zones on the same date.
The selected-row contribution is `-shadow price × (PTDF zone - PTDF reference)`.
The SDAC market-time-unit calendar is hourly through delivery day 2025-09-30 and quarter-hourly
from 2025-10-01, so the view generates the full day independently of JAO's sparse binding-row feed.

## [2026-09-10] query | What the Electricity Maps API provides

The first inventory probed legacy v3 route names and mistook their 401 responses for product
entitlements. The current v4 API separates electricity mix, flows, total and reported load, net
load, European day-ahead prices, US locational prices and carbon signals. With the project key,
day-ahead price forecasts returned 24 hourly points for all twelve Core zones; electricity mix,
flows, total load, net load and carbon intensity returned the present hour plus 24 ahead for
Germany. Their rolling histories worked, while arbitrary `past` and `past-range` requests remained
denied. The price-specific `actual` route still returned all 24 hours of 2024-08-29 for every Core
zone, so Electricity Maps can provide the backtest's settled prices but not its historical grid
signals. The catalog contains no bids or bid curves. A same-hour check also found the mix's
aggregate flows and the dedicated neighbour-flow forecast implying opposite German net-position
signs, so that input is unsafe until clarified or guarded by an invariant. Created
electricity-maps-api and corrected the backtest source decision. No credential or authenticated
response value was retained.

## [2026-09-10] change | JAO's Static Grid Model: real transformer ratings and impedances
The Core Static Grid Model (5th release, 2024-03-29 — the one in force on 2024-08-29) fetched as one
1.7 MB zip and reduced to 520 transformers (136 of them phase shifters) and 2,967 branches (2,633
lines, 334 tie-lines). Nothing derived from it is committed: JAO's terms reserve every right of
reproduction and permit only internal use, so `jao_static_grid.fetch` writes into a gitignored
`data/jao-static-grid/<release>/` and is the only way to obtain the tables. `EIC_Code` is the key the
publication feed already carries, and 103 of the day's 106 element EICs join, including all 17
monitored transformers and phase shifters.
Four quirks measured. The real column names are on the second row, under a merged banner. The current
rating is `Max`, falling back to `Fixed` then `Min` — only 339 of 520 rows have `Max`. A row is a
phase shifter when `Theta θ (°)` is populated (136), which the names do not tell you: 99 of those are
named `TR`, and JAO's own feed disagrees with the workbook in both directions. And `EIC_Code` is not a
key — two RTE pairs share one EIC while differing in rating and impedance, a tie-line appears once per
TSO owning an end, and 29 line rows carry none at all.
And a published reactance is not always a usable one: one transformer has x = −11.7 Ω and one line
has x = 0, which in a power flow is a short circuit rather than a small impedance. Neither is
repaired — the workbook says what it says — both are flagged `x_physical = False`.
The headline number: JAO's real transformer ratings have a median of 790 MVA where PyPSA-Eur's
placeholder (`build_osm_network.py:1245`, the summed line capacity at the busier bus) has 4,425 MVA.

## [2026-09-10] change | No JAO bytes in a public repository

JAO's [terms](https://www.jao.eu/terms-conditions) reserve all reproduction rights, limit use to
internal information purposes and forbid Content being disseminated, copied, extracted or
distributed without written authorisation. This repository is public, so `data/jao/2024-08-29/`
(the four CSVs) and the three captured API responses under `tests/fixtures/jao/` are deleted and
both paths gitignored. Reproducibility is unharmed: the endpoints are public and keyless, and
`python -m coppersushi.data_sources.jao fetch 2024-08-29` rebuilds the tables byte for byte.

The tests now run on `tests/fixtures/synthetic-jao/`, written to JAO's response shape with invented
TSOs, EICs, substations and numbers, and carrying every quirk the real capture was kept for: two
TSOs publishing different `fmax` on one tie-line, trailing whitespace on names and substations, a
contingency branch published wholly as `"NA"`, the four external and two equality constraints, a
non-presolved row, prices in hours the domain feed does not cover, and the untyped element — an
EIC and a limit with `elementType: null` and `"NA"` everywhere else.
The real measurements those stand for stay here and in the entry above, not in the tree.

## [2026-09-09] change | JAO's two feeds land as four tables
2024-08-29's Core domain and shadow prices fetched hour by hour on the CET market day and reduced to
`data/jao/2024-08-29/` (gitignored; see the 2026-09-10 entry): 1,738 element rows over 106 EICs, 4,169 contingency rows, 78 shadow prices on
13 binding elements, 192 external constraints, 145 distinct substation names, 1.0 MB. `coppersushi/cnecs.py`
owns every quirk of the feeds; `coppersushi/data_sources/jao.py` owns only HTTP and CSV.
Four quirks measured rather than assumed. Names carry trailing whitespace (105 of 113 `cneName` values),
so nothing joins until stripped. One tie-line monitored by two TSOs carries two `fmax` values
(Cirkovce-Heviz: ELES 1109 MW, MAVIR 1386 MW) — the tighter one binds, flagged, and a differing `fmax`
without a differing TSO raises. Contingencies come structured, one entry per outaged branch, not parsed
from `contName`. And **a missing `elementType` does not mean a row is not an element**: JAO publishes real
elements with real EICs and real limits whose location metadata is absent — `St. Peter 2 - Salzburg 455`
(EIC 14T-220-0-00455F, 220 kV APG, fmax 624) was being dropped from `elements` and misfiled as an external
constraint, including in the four hours JAO actually presolved it. Non-physical now means what the handbook
says: an External or Equality Constraint name, or the literal `"NA"` EIC.

## [2026-09-09] change | Snapshots follow the Core market day, hourly
The shelf solved UTC days at 2-hour resolution; JAO publishes hourly on the CET market day, so a JAO hour had no snapshot to land on without a mapping rule. Config now runs 24 hourly snapshots from 22:00Z to 22:00Z (23 or 25 across a clock change), derived by `coppersushi/market_day.py` rather than hand-typed. Both OPF networks re-solved and re-promoted; `opf-2013-07-17-v1.nc` is left alone, being a 2022-fork artefact that cannot be reproduced. Also corrected pypsa-eur-sibling: the checkout has one remote, `origin`, pointing at the fork — upstream is not a remote at all, so the documented `master` sync was a no-op against itself.

## [2026-09-08] backtest | One day scored against JAO and settled prices
2024-08-29 solved on the OSM grid and compared with JAO's 78 binding CNECs and settled Core prices. Zone-pair rank correlation went -0.03 -> +0.29 and price bias -119 -> -60 EUR/MWh across four runs; the whole gain came from pricing CO2 (Instrat daily EUA), with dynamic fuel prices and the 2025 cost vintage worth about a point each. Congestion *location* never correlated (rho ~0) — that is jao-grid's lever, not a cost one. New page backtest-2024-08-29; two upstream bugs found and patched on the fork.
## [2026-09-08] lint | Cutout naming corrected: the weather year follows the day
`europe-1940-2024-era5` appeared in pypsa-eur-sibling and the sushi-2 spec as the prebuilt cutout in play. It is neither: it names a CDS build recipe in upstream's `cutouts:` map (404 as a file), while `atlite.default_cutout` is `europe-2013-sarah3-era5`. Cutouts are one calendar year, so the 2024-08-29 day needs `europe-2024-sarah3-era5`. Upstream already rejects a mismatch (`sel(time=...)` raises), but only after the 6.7 GB download and without naming the cause, so a config test now checks the two years agree up front. Found by dry-running the 2024 day: the DAG resolved `retrieve_cutout` to the 2013 file. Sushi-2 step 2 gains the cutout as its third change.

## [2026-08-19] setup | Wiki instantiated at repo top level

## [2026-08-19] ingest | The Copper Plate Must Die + Copper Sushi blog posts
Both posts fetched from 121gigawatts.org (text via RSS, figures reviewed in browser) into raw/. Created copper-plate-problem, copper-sushi-app, codebase-v1 (session knowledge: architecture, 2026 modernization, milkshake lineage).

## [2026-08-19] lint | Goldfish review of the Sushi 2 spec → major revision
Three fresh reviewers. Kept: HVDC links pinned to measured values (lpf can't solve them) → FR–DE is the falsifiable AC comparison, ES–FR the case study; multi-day validation (boring + eventful); QP → proportional rescaling; 15-min resolution; irradiance layer deferred (satellite products likely eclipse-blind); entsoe-py #480 and no-prebuilt-nc schedule facts. Dropped: the pre-registration page entirely (tolerances/pass-fail = rigid frame on an open exploration); validation is now exploratory with honestly reported calibrations. Meta-lesson → spec/goldfish skills amended for iterative depth.

## [2026-08-19] ingest | Copper Sushi 2 spec (grilled from the vault note)
Grill settled: in-place rewrite on main (v1 tagged + GitHub-released), pipeline first / viz deferred, NUTS3 load prior kept, hosting out of spec, target days (Sep 11 absolute). Created sushi-2 (architecture), sushi-2-pre-registration (DRAFT — tolerances await sign-off), specs/sushi-2 (burn-down).

## [2026-08-19] ingest | Agent workflow design (grill/spec/goldfish)
Distilled the design conversation behind AGENTS.md rules 7–8 and the three new skills into agent-workflow-design. Sources (linked, not copied — copyrighted): Rensin's Elephant-Goldfish, Hirschfeld's lifetime layering, Cherny's YC talk (Jul 2026), Musk's five-step algorithm. Includes rejected alternatives per the design's own doctrine.

## [2026-08-19] decision | Specs may live in coppersushi-wiki/specs/
Large specs may burn down in committed coppersushi-wiki/specs/ (indexed as working memory, never as settled knowledge); gitignored specs/ stays the default. Skill + agent-workflow-design amended.

## [2026-08-19] decision | Lightweight architecture-review pilot begins
Added an implemented-only Mermaid dataflow to the Sushi 2 architecture page, an Architecture delta PR convention, and a finite direct-I/O boundary for source/sink adapters. Planned topology stays prose until it lands; automatic extraction and graph CI await evidence from three real PRs.

## [2026-09-01] ingest | Timezone handling: explicit-timezones rationale and the PyPSA boundary
PyPSA rejects tz-aware snapshots at every version — numpy datetime64 → xarray → netCDF/CF, none carry a zone — so snapshots are naive meaning UTC, converted only in pipeline/flows.py. Performance myth debunked (the zone is dtype metadata; tz_convert is O(1)); Arrow/Polars unsupported upstream (coerced away on import). Created timezone-handling.

## [2026-09-02] ingest | Map engine: plotly's MapLibre path is unusable at our volumes
Rendered v1 and the OSM topology through the same figure code on `Scattermap` + Carto Dark Matter: >45 s main-thread block on first render for both, instant on the Mapbox path; Carto look rejected. Recorded in codebase-v1 with deck.gl on Mapbox Dark as the keep-the-look exit; spec caution replaced.

## [2026-09-02] ingest | Nodal disaggregation survey
PyPSA-Eur's 60/40 GDP/population load split is superseded by its own JRC Energy Atlas adoption (v2026.02.0) and by Mu et al. 2026 (metered validation); ENTSO-E per-unit actuals need a JRC-PPDB-OPEN + GEM geolocation join because powerplantmatching yields no coordinates; no historical-dispatch mode exists in PyPSA-Eur. Created nodal-disaggregation; architecture item 2 and spec steps 1/3 revised.

## [2026-09-02] decision | Pivot: OPF constrained by measurements replaces measured injections + lpf
Load is unobservable below the bidding zone and the border check cannot separate load from generation errors, so Sushi 2 becomes a v1-style OPF on the OSM grid run from the refreshed PyPSA-Eur fork (HiGHS), with zonal actuals calibrating renewables and per-unit actuals fixed as constraints. Architecture page and spec rewritten; demo day = newest comfortably fetchable.

## [2026-09-02] setup | Upstream-contributions ledger
Started upstream-contributions: entsoe-py #480/#534, a PyPSA-Eur hindcast mode, and stale historical series as candidates; atlite #257/#261 as precedent.

## [2026-09-02] ingest | PyPSA-Eur fork layout and hygiene
Fork master becomes a pristine upstream mirror (superseded the same day by the pinned-sibling decision below); 2022 history archived as `legacy-2022` and the `coppersushi-v1` tag. Created pypsa-eur-sibling.

## [2026-09-02] decision | Working OPF first; true-up to actuals later; PyPSA-Eur as pinned sibling
Review (Ljube): drop validation and all true-up steps from the Sep 11 cut — a working OPF for a 2024 day, drawn and hosted. PyPSA-Eur runs from a sibling checkout pinned by a file in this repo (submodule rejected: per-worktree clones and data).

## [2026-09-02] decision | Dataflow graph carries planned parts, dashed
The architecture graph was implemented-only; plans lived in prose. It now holds planned nodes and edges as dashed `planned`-class parts that feature PRs turn solid. Rule `architecture-delta` and the review-graph spec amended.

## [2026-09-02] ingest | How we contribute upstream
Digested PyPSA-Eur's contributing guide and PR template (AI-contribution rule, release notes, pre-commit) and the fork-rehearsal process settled while preparing three `clusters: all` fixes; added to upstream-contributions.

## [2026-09-03] decision | Rule provenance as the ablation lookup
Rule and skill lines record the observed stumble that earned them in rule-provenance, kept out of the rules and skills so those stay imperative; the `ablation` rule points there.

## [2026-09-07] decision | One package, boundary as a module list
`pipeline/` (sources, sinks) and `scripts/` folded into `coppersushi/`, modules named by domain noun. The dataflow that justified role folders is PyPSA-Eur's; this repo specifies the model, shelves its results and works on the network in memory. The I/O boundary is now the two modules the architecture test names. Retired `narrate-slow-ops` (the one slow step delegates narration to snakemake); `explicit-timezones` stays although nothing constructs a timestamp today, because its stumble was observed and true-up brings timestamps back; the goldfish pass also restored the "How we contribute" section a rebase had dropped from upstream-contributions.

## [2026-09-08] ingest | Flow-based versus NTC capacity calculation
Distilled how cross-zonal capacity reaches EUPHEMIA: NTC pipes per border on most European borders, flow-based CNEC constraints (PTDF, RAM, shadow price) in Core since 2022 and the Nordics since 2024, the 70 % minimum-RAM rule, and JAO's publication timeline. Framed the nodal OPF as the full-information version of flow-based coupling and listed what it does not reproduce. New page flow-based-market-coupling.

## [2026-09-08] decision | JAO's elements on our grid as a separate task
JAO's finalComputation carries substation names, element types and the TSOs' own limits per element and hour; OpenStreetMap carries the coordinates PyPSA-Eur's extract drops. Matching the two gives a map of what limited Core trade on a day and true limits for our lines and transformers (PyPSA-Eur's 2000 MVA transformer default against real 555–607 MW units). Split out as specs/jao-grid because it needs nothing from the OPF; the congestion forecast consumes its outputs.

## [2026-09-08] ingest | How Core's capacity is computed: three documents
Digested the Core TSOs' 2018 explanatory note, JAO's publication handbook and the EUPHEMIA public description into a new `literature/` folder, one link-only page per document, and synthesised them in core-capacity-calculation: each TSO models its own grid and sets its own elements, limits, margins and shift key; Coreso merges; Coreso and TSCNET run one DC load flow with contingency analysis on the merged model; TSOs may only cut; JAO publishes; the exchanges clear. The 2018 note predates the 70 % rule, advanced hybrid coupling and the Central Europe merger, recorded on its page. The flow-based page's NTC section now points there instead of repeating the process. Decided in the grill: the folder holds every authoritative document the wiki draws on, added sparingly; link only, no raw copies, because EUPHEMIA's notice forbids reproduction and one rule beats two. A goldfish critic caught a wrong 70 % reading (the 20 % floor stays, the larger applies), a wrong nuclear-exclusion list, a CWE figure attributed to Core, and actors the documents never name.

## [2026-09-08] decision | Fork layout: pristine master, `coppersushi` integration branch, tagged pins
The fork's `master` stays a mirror of upstream so each rehearsal PR shows one fix; the pin is a tested head of the `coppersushi` branch — upstream `master` plus the not-yet-merged fixes cherry-picked on top, nothing else, rebuilt whenever either moves; the fork's open rehearsal PRs are the record of the layers, in PR-number order. Rebasing orphans old pinned SHAs, so every pin gets an immutable `pin/<YYYY-MM-DD>-<what is new>` tag on the fork; a rule, not a check in the runner. Rejected: fixes on the fork's `master` (breaks the rehearsal PRs' base and wins nothing, the runner is branch-blind) and merge-sync (a merged integration branch cannot absorb a topic branch amended during review without duplicating its commits).

## [2026-09-09] decision | The pin moves only with a promotion
A pin bump for two inert layers was drafted and withdrawn: the pin is provenance for the sanctioned networks, not a latest-tested pointer, so it moves only in a commit that also promotes a network — as the first pin did. Pinning on every branch expansion was weighed and rejected: each promotion is a permanent LFS object, and a re-solve without a model change swaps in an equal-cost but different vertex (the withdrawn solve matched the sanctioned result in objective and every nodal price yet differed in flow on 1,723 of 7,371 lines), a visible change with no cause.

## [2026-09-09] query | Zonal spreads are shadow prices times PTDF differences
Checked on JAO's own numbers for 2024-08-29: the shadow-price page's PTDFs times its shadow prices, summed per hour, reproduce the price-spread page across 874 zone-pair hours (correlation 0.997, right sign on all 202 spreads above 20 €/MWh; within 2 % in ten hours, off by up to half in the others by an hour-varying factor, so constraints missing from the page rather than a scaling error; which ones is open). Recorded on flow-based-market-coupling as the bridge from binding elements to prices that needs no nodal price. Same check surfaced web-service facts the handbook lacks, now on its digest: a structured `contingencies` list per row, `hub_` PTDF columns on the shadow-price page, the price-spread sign convention, the page names. specs/jao-grid corrected accordingly: contingencies need matching, not parsing; the shelf holds no 2024 day yet; one transformer among the day's thirteen binding elements.

## [2026-09-09] ingest | Aggregated bid curves, and the carbon price in the bid proxy
The exchanges publish each zone's aggregated curves, all NEMOs combined, since October 2021, as paid internal-use subscriptions: EPEX per market area via the EEX webshop, Nord Pool per region; seven Core zones covered, none of CZ, HU, HR, SI, SK. Recorded on flow-based-market-coupling with why the cost proxy must carry the day's allowance price: at about €70 a tonne it re-orders coal and gas.

## [2026-09-09] query | The day-ahead chain step by step, and one row of the domain
Every heading another page links, not only vocabulary entries, is one token so GitHub and Obsidian resolve the same link. New wiki rule `term-anchors`, after D2CF was met cold in the spec and ordinary multi-word headings then failed the same cross-viewer check.

Review follow-up: the standard median of first-hour slack is 768 MW, the average of the two middle rows, not the previously reported upper-middle value of 775 MW. The page now quotes JAO's full contingency name, links the Core-versus-whole-market constraint distinction, and restores Lixhe–Gramme's 12 % Belgium–Netherlands sensitivity and −0.421 ALEGrO coefficient. The post-nomination 20 % floor remains: Equation 19 applies it to final RAM and the following paragraph permits a lower TSO factor only for operational security. The explanatory-note diagram now distinguishes presolve and the 08:00 pre-final publication from nominations and the 10:30 final publication; its Central Europe note records that the cited decisions establish the merger but do not establish its application date.

core-capacity-calculation restructured and renamed core-day-ahead-capacity-calculation as the reference for the August 2024 process. An actor map leads into the vocabulary; one row, APG's Obersielach–Podlog tie-line under the outage of Maribor–Kainachtal 1, is read in dependency order on 2024-08-28 and 29, then carried through all fourteen net-position terms to binding, its shadow price and the exact €31.61/MWh Austria–Slovenia spread at 00:00. The eleven steps use a fixed actor, input, work, publication order; dataset-wide checks follow them. Lixhe–Gramme remains the worked minimum-margin lift. Verified on JAO's rows: `ram = fmax − frm − fcore + amr − cva − iva − fltn + ltaMargin` on all 116 presolved rows of the first hour; the minimum-RAM lift in its two-floor form, `minRamTarget = max(0.20, minRamFactor / 100 − fuaf / fmax)`, on all 11,560 non-equality rows; `fref = frefInit − fnrao` on all 7,019 rows with a remedial-action effect, with 3,512 negative and 3,507 positive values; `fmax = √3 · 400 kV · imax` on all 10,080 rows of the 380 kV level; `fcore = fref − Σ ptdf · NP` at D2CF's net positions with ALEGrO at its 713 MW reference flow, within 15 MW on all element rows. The 220 kV label is not one calculation voltage: 662 of 918 rows match 225 kV and 256 match 400 kV, but the page does not infer an unpublished calculation voltage from that pattern. Day to day: 479 of 487 elements, 97 % of rows and 89 of 108 presolved element rows shared between the two days. Goldfish reviews found what the first draft missed: the 116 presolved rows include four equality rows beside ALEGrO's four bounds; `fnrao` is signed relief; `ltaMargin` was zero everywhere and its exact role remains unstated; a binding facet outside the flow-based shadow-price feed has no published row; `frm` is the flat 10 % default; Poland's whole-market net position was capped every hour through the allocation-constraint feed; Coreso is the merging agent. The final pass also separated Core capacity calculation from Europe-wide zonal clearing, scoped the page explicitly to the hourly 2024 process, qualified the shadow price as a dual after order selection, and distinguished publication ownership: exchanges publish zonal prices; JAO publishes net positions, shadow prices and price spreads. New wiki rule `page-names`, after two generic names in one day.


## [2026-10-04] decision | Lambda hosting direction

Recorded the eventual Lambda and S3 direction in [copper-sushi-app](copper-sushi-app.md#hosting), separate from PR #95. The target is low idle cost and occasional visitors; roughly 30-second cache misses are acceptable, viral capacity and whole-day background fetching are not requirements. Migration still needs an end-to-end deployment check.


## [2026-10-09] decision | Independent day-ahead price forecast

Established the `forecasts/` project: Germany–Luxembourg quarter-hour prices at an 11:00 German-local information cutoff, one CatBoost model with five quantiles and weighted interval score. Public fundamentals, fixed-lead weather, demand availability handling and chronological all-date evaluation form the first build. Filed the data checks and light evaluation contract, brought reusable diagnostic evidence into the repository, and added the dataset/evaluation implementation spec. Raw downloads remain ignored local inputs. This is a design handover; no quantile-model performance, competition participation or daily service is claimed.

## [2026-10-09] ingest | Lovable CNEC interaction review

Inspected the public WelfMaxxing port in Chrome: border, transformer and line-interior clicks select constraints and show comparison rays. Reproduced a stale tooltip across interval changes, incorrect export-cap wording using €/MWh, and ray labels without units. Recorded the port candidates and regression cases in the port-back spec (now covered by [the CNEC app documentation](copper-sushi-app.md#the-cnec-page)); source arithmetic and the feature subset remain to be checked and agreed.

Agreed direct border/transformer/line selection, selected-border highlighting and comparison rays. The rays must isolate the selected constraint's signed contribution to the zonal price difference, including for border constraints; observed price spreads are not a substitute. Control layout and automatic versus explicit reference selection remain open. Captured the distinction between physical PTDFs and the coefficients of the actual border constraint, plus cancellation between contributions, in the spec.

Added previous/next market-time-unit buttons and minor timeline ticks to the port scope; deferred collapsible controls. Reference-zone behaviour remains open.

The border feature is defined by intent: highlight a country when its country-wide import/export cap binds, then show that cap's signed contribution to the price spread. Lovable's mapping of interconnector-labelled rows is not the specification. The remaining data question is availability of the intended cap and its published shadow price.

The supplied Lovable implementation report identifies `activeFbConstraints` rows 286719, 286718 and 286717 at 2026-09-11 22:00 UTC (delivery day 2026-09-12, 00:00 CEST): SwePol, COBRA and ALEGrO export limits, with coefficient +1 respectively on `PL_SE4_SwePol`, `NL_DK1_COBRA` and `ALBE`, and zero on the Core-country hubs. This raw-row report has not been independently fetched. The supplied code maps names to country outlines and computes border rays as `price_other − price_reference`; physical-row rays instead use `-shadowPrice × (PTDF_zone − PTDF_reference)`. The former is the wrong quantity for the agreed feature.

For those reported coefficient vectors, each row's direct contribution to a Core-country-pair spread is zero in this decomposition. That does not mean relaxing the cable cannot change the clearing outcome, nor that its shadow price alone is the complete cable-end country spread. [N-SIDE's AHC explanation](https://www.n-side.com/en/insights/introduction-of-advanced-hybrid-coupling-in-the-core-region-of-the-european-day-ahead-market/) distinguishes country-to-virtual-hub contributions from the interconnector and the other region's contributions. A row's signed coefficients must be verified before using an extra direction multiplier; the display's `OPPOSITE` label alone is not a reason to flip them again.

## [2026-10-09] query | Forecast implementation readiness

[Reviewed the forecast handover](price-forecasting/evaluation.md#limitations) against its diagnostic scripts and provider documentation. Recommended the bounded research build, with the historical availability claim narrowed to match its evidence, prospective input snapshots, and fixed controls to separate price/calendar skill from weather and demand value. Archive-induced demand missingness can differ from live availability. These are review recommendations, not amendments to the agreed spec.

## [2026-10-09] query | Country-cap duals and flow-based scaling

Independently fetched the September 12 JAO rows: the three external rows limit virtual hubs, while Poland's aggregate allocation feed supplies limits without shadow prices. Filed the cap-sign algebra and source audit in [country import/export caps](country-import-export-caps.md). Cross-CCR `DA_PL_AC` is a possible adjusted-price source, but its `PL_ALT` definition is unconfirmed and 96 daily rows share only 24 timestamps. No reliable quarter-hour cap attribution is established from it.

Corrected the earlier inference that the August 29 18:00 CEST spread lacked €113/MWh of published constraints: 595.318814 divided by JAO's α=0.8401168134 reproduces 708.61 €/MWh. This demonstrates the need to distinguish raw FB terms from normalized attribution; it does not establish a universal divide-by-α rule. Updated the fundamental pages and refocused the selection spec on intended behaviour, independent of the prototype implementation.

## [2026-10-09] query | Polish cap attribution established empirically

Compared cached quarter-hour prices and physical constraints against JAO feeds for six days: September 10, 12, 30 and October 2, 7, 8. Across 576 intervals, `market price − PL_ALT` is zero in all 341 slack intervals, negative in all 206 export-bound intervals and positive in all 29 import-bound intervals. Independently, `PL_ALT − Slovakia price` matches the alpha-normalized physical-constraint sum within €0.02/MWh in every interval. This supports using the difference as the Polish cap component without waiting for provider clarification.

Recovered the truncated quarter-hour timestamps by ascending within-hour row ID, independently checked through net positions: 506 unique matches, no contradictions; chronological order is the only fixed permutation fitting each day. Documented guarded reconstruction and the limit of the inference: Poland is covered, other country caps are not established. Raw and derived price data remain in the ignored local cache; the wiki records aggregate validation only.

## [2026-10-09] decision | Forecast defaults and feature comparisons

Recorded the agreed [evaluation defaults](price-forecasting/evaluation.md#defaults): local-clock price matching, missing weather, fixed calendar features, source-failure fallbacks and pooled training-error quantiles for the simple reference. Three fixed feature sets measure the added value of weather and demand. The implementation spec links these decisions; exact dates, remaining price features, model settings and minimum reference history remain to be frozen before fitting.

## [2026-10-09] decision | Forecast inputs in S3, local training first

The [forecast infrastructure design](price-forecasting/forecast-infrastructure.md) selects fixed Parquet input snapshots in S3, local Metaflow execution and local MLflow experiment tracking. Storage follows batch access and reproducibility needs. Cloud scheduling, shared tracking and a separate catalog remain later decisions. The first iteration can evaluate models without deploying cloud compute.

## [2026-10-09] decision | Forecast reproducibility and deployment principles

The [infrastructure design](price-forecasting/forecast-infrastructure.md) makes exact provenance and one-command reproduction the forecast promise. Storage selection follows required reads and writes, with complexity justified by demonstrated needs. The later deployment preference is Metaflow with Step Functions and AWS Batch on Fargate, using Terraform for infrastructure; an end-to-end deployment check precedes adoption. The first iteration remains local execution with inputs in S3.

## [2026-10-09] decision | Separate forecasting product architecture

The [forecast product overview](price-forecasting.md) owns its independent dataflow graph. The power-flow product page contains only its own pipeline. Architecture deltas belong to the affected product; the root rule now expresses that boundary.

## [2026-10-09] decision | Point-in-time correctness as a forecast promise

Elevated point-in-time correctness beside reproducibility in the forecast design. The input contract distinguishes valid time, source issue/update time and retrieval time, with explicit availability evidence. Acceptance now includes an adversarial leakage test against an enlarged candidate history, covering input selection, training labels and learned transformations. Historical timing assumptions remain visible in reports.
## [2026-10-09] ingest | SDAC 2026 country-cap inventory

The Market Coupling TSOs' April 2026 inventory lists Poland alone under net-position allocation constraints. TenneT's official notice ends the Dutch country cap on 2023-12-15. Corrected the interpretation of older handbook examples: absent Dutch/Belgian cap duals are not unexplained coverage gaps for 2026. Filed every Core bidding zone's status, including Luxembourg's shared zone with Germany, and distinguished cable ramping and Italy's line-set constraint from aggregate country caps.

Corroboration: all non-Polish zones' price differences against Slovakia match the physical-constraint reconstruction within €0.02/MWh across the six cached days; the reference comparison is an identity. A wider scan completed 101 UTC days, 9,696 allocation rows with no Belgian cap and 35,081 active FB rows with no aggregate country external constraint. The full-year attempt encountered rate limiting and is not claimed complete. Verified the API's two-day range limit. Updated the spec to use Polish attribution and leave countries without aggregate caps unhighlighted.

## [2026-10-09] query | Classifying every collected JAO row

Corrected the overly narrow country-cap-versus-lines/transformers taxonomy. A complete 19,904-row final-domain interval on September 12 also contains 22 virtual-hub bounds and four coupling equalities. After joining cached types by EIC, 128 rows still lack an asset subtype and another 68 lack usable EIC/type/endpoints. Filed the taxonomy, counts and unresolved cases in [JAO constraint types](jao-constraint-types.md), with local per-row audit CSVs.

Classified the 3,444 cached active physical rows: 114 rows across seven EICs retain subtype gaps. A separate October 8 active-LTA export has 42 of 49 rows with positive duals. The annual download attempt remains incomplete: bulk exports share the JSON API's two-day limit, and the earlier scan reached rate limiting. No full-year absence of unknown constraints is claimed.

## [2026-10-09] query | Arithmetic attribution checks

Checked all 38,016 Core zone-pair spreads across six cached days: alpha-normalized physical terms plus Poland's cap component agree within €0.02/MWh, maximum €0.01371/MWh. Seeded antisymmetry, additivity, reference/slack invariance and cap-complementarity checks pass. Removing the cap or alpha correction produces thousands of failures. Filed the empirical tolerance and the Polish-price dependency in [price attribution](flow-based-market-coupling.md#attribution-validation), rather than claiming a universal proof.

For October 8, 568 positive LTA facets agree with `(1−α)` times the adjusted directed spread within the observed integer publication precision; 15 virtual-hub facets remain unchecked without hub prices. This supports the scaling interpretation and warns against adding two normalized representations of the same spread.

## [2026-10-09] query | Complete paced annual constraint audit

Completed 549 sequential public API requests for 2025-10-09–2026-10-09 UTC, with zero rate-limit responses. Verified all 35,040 allocation quarter-hours, FB published `totalRows`, absence of duplicate source rows and agreement between CSV and summary totals. Allocation and LTA omit `totalRows`; sparse LTA completeness is not independently established. The year contains 129,001 active FB rows, 35,040 allocation rows and 9,327 active LTA timestamp rows. Poland alone has aggregate country limits; the external FB rows are virtual-hub bounds.

Filed 287,354 classified rows/facets and the audit scope in [JAO constraint types](jao-constraint-types.md#active-audit). Retained 4,448 physical rows across 22 EICs with unresolved subtypes. Clarified that “separate” means separate feeds, not absent from the year, and that an annual active-feed audit is not an exhaustive download of non-binding final domains or all SDAC mechanisms.

## [2026-10-09] query | Energy-Arena historical forecast benchmarks

Verified challenge 8 and archived submission selection through the authenticated API. [Benchmark findings](price-forecasting/energy-arena-benchmarks.md) recommend Eiser's pre-11:00 fundamentals forecast: 20 completed eligible dates and our exact five quantiles. Its later EXAA versions must be excluded. The chart API also exposes evaluation-only histories, including NaiveBenchmark from January 15. Short Eiser coverage leaves the full-period local reference necessary.

## [2026-10-09] ingest | Virtual-hub mapping and endpoint attribution

Filed the published Core interface mapping and N-SIDE's three-part price decomposition in [virtual-hub interconnectors](virtual-hub-interconnectors.md). Distinguish topology from validated direction and dual scaling, and retain adjacent bidding-zone identities. Zero Core-country coefficients do not establish zero contribution in an endpoint-to-endpoint decomposition. The annual sweep has positive virtual-hub bounds in 74.1% of intervals, including ALEGrO in 66.0%; interface frequencies overlap.

Agreed automatic references: local bidding zone for in-zone assets, oriented sending endpoint for interconnectors, PL for the country cap. Added virtual-hub interface selection and validation of its endpoint-price contribution to the feature scope; equality and standalone LTA selection remain separate. Missing attribution never becomes an observed-spread fallback.

## [2026-10-09] query | Longer Energy-Arena benchmark histories

Downloaded contiguous 11:00-cutoff chart windows for five participants. [Benchmark findings](price-forecasting/energy-arena-benchmarks.md) establish BerriJ's 170 complete days from April 22 and NaiveBenchmark's 267 from January 15, through October 9; both omit the platform-excluded July 12. TelescopeEnergy has 100 eligible days, concentrated from July. BerriJ offers longer comparison coverage, but its model and input provenance remain undocumented.

## [2026-10-09] decision | Forecast experiment history

The [research-history design](price-forecasting/forecast-infrastructure.md#research-history) extends reproducible runs with proposals saved before execution, links to motivating experiments, and conclusions with evidence and decisions. MLflow holds this history; the wiki holds accepted design decisions. The harness is follow-up work after the first local baseline. Reused evaluation results are development evidence, not an untouched holdout.

## [2026-10-09] query | ALEGrO bound attribution

Independent stationarity and observed BE–DE spread checks passed on all 114 ALEGrO binding intervals on 2026-09-12 and 2026-10-08. [Virtual-hub interconnectors](https://github.com/zoltanmaric/coppersushi/blob/75065ba859c8b4873bbbdd6a990e7e17240fdd06/wiki/virtual-hub-interconnectors.md#alegro-validation) defines the signed middle term and paired-end treatment: shared asset identity does not make distinct dual rows duplicates. Newer interfaces still need adjacent-region validation.

## [2026-10-09] query | Polish cap publication precision

The 03:15 CEST September 12 example has a one-cent difference between JAO’s adjusted Polish price and the displayed other-Core price. [Country caps](country-import-export-caps.md#poland-validation) records the selected term, observed spread and remainder separately.

## [2026-10-09] decision | Experiment procedure belongs in a skill

The [forecast-experiment skill](../.agents/skills/forecast-experiment/SKILL.md) owns the procedure for proposals, evidence and conclusions, with a pointer in forecast agent instructions. Agents follow it manually; only automation remains follow-up work. The [infrastructure page](price-forecasting/forecast-infrastructure.md#research-history) retains the storage decision without repeating the procedure.

## [2026-10-13] query | Adjacent-region endpoint attribution

A paced [nine-interface audit](https://github.com/zoltanmaric/coppersushi/blob/22d935e0615cfdbc8b9618812bdd8d5c412a15ae/wiki/virtual-hub-interconnectors.md#adjacent-validation) sampled 40 binding cases over two delivery days. Nineteen lossless candidate reconstructions agree within €0.02/MWh; the remainder cannot be treated as publication precision. Nordic opposite endpoints are now mapped explicitly. Nord Pool documents loss pricing and ramping constraints, but the audit does not identify each residual’s cause. Loss-aware scaling and independently published missing terms remain open.

## [2026-10-20] decision | Choosing the next forecast experiment

The [forecast-experiment skill](../.agents/skills/forecast-experiment/SKILL.md) now covers selection among competing proposals. Selection history belongs with the proposals in MLflow; the wiki does not hold a second research backlog. [Rule provenance](rule-provenance.md) records why the procedure was extended.

## [2026-10-20] decision | Separate forecast proposals from executions

Proposal-only MLflow records appeared as finished runs in the forecast UI. The [research-record contract](price-forecasting/forecast-infrastructure.md#research-history) now places proposals, selection decisions and a decision index in the wiki. Actual MLflow executions retain frozen proposal copies, results and conclusions; wiki outcomes link back to that evidence. The [skill](../.agents/skills/forecast-experiment/SKILL.md) replaces the earlier storage convention and requests readable run names. Migration of the open forecast stack's existing records remains separate from this harness change.

## [2026-10-27] decision | Lambda trial before hosting cutover

The hosting trial retains Dash behind AWS Web Adapter and uses private S3 for validated
cache entries. Read-only image filesystems and concurrent endpoint discovery require
explicit cache changes. See [AWS Lambda hosting](../coppersushi/infra/lambda/README.md); production
cutover remains a separate decision after measured trial behavior.

## [2026-10-27] query | CNEC slider cold application work

A slow trial slider invocation had no Lambda initialization. Fresh processes loaded the
full solved network just for polygons; bundled outlines and deferred OPF imports remove
that work from CNECs. [Startup contract](https://github.com/zoltanmaric/coppersushi/blob/6d49a20089a69e3468ea59a15ff0ffdcdef199ff/infra/lambda/README.md#runtime).

## [2026-10-27] decision | AWS production hosting approved

AWS Lambda, S3 and CloudFront are the production hosting choice. The deployment is
verified; the blog iframe update remains pending. Static OPF hosting is deferred.
See [hosting](../coppersushi/infra/lambda/README.md).

## [2026-10-28] decision | Retire JAO matching and true-up direction

The JAO-to-PyPSA branch matcher, original-voltage build and rating true-up are no
longer planned. Published-constraint mapping continues to use substation names;
the implemented JAO readers remain. The voltage-simplification findings live in
[pypsa-eur-sibling](pypsa-eur-sibling.md#voltage-simplification).

## [2026-11-03] ingest | JAO availability and response retention

Recorded the observed 503/recovery bounds, the limits of public outage monitors,
and the distinction between existing validated S3 bundles and proposed raw-response
retention in [JAO availability](jao-availability.md).

## [2026-11-03] query | Polish attribution publication coverage

[PSE's May 6 Cross-CCR launch](country-import-export-caps.md#publication-coverage) explains the sampled historical cutoff; direct checks agree on either side. No official endpoint release deadline or empty-response semantics were found. A full 25-hour query for October 25 exposes a missing Polish hour while Core net positions include all 100 quarters; the application request window is correct.

## [2026-11-03] query | JAO request-rate contract

Found JAO's October 2025 notice establishing 100 requests/minute per user or IP. Added the source and the previously successful aggregate 40/minute bulk-query pace to [JAO availability](jao-availability.md#rate-limits). The Polish sweep's 429 headers were not retained, so Retry-After behavior remains unknown.

## [2026-11-03] query | Meaning of price attribution

Defined [price attribution](flow-based-market-coupling.md#attribution) with a numerical example, distinguishing supplementary calculation inputs, resulting price contributions, and the separate question of prices after removing a constraint.

## [2026-11-05] decision | Reviewed CNEC mappings support educational use

The project treats its free, noncommercial explanation of market constraints as
Legitimate Use under JAO's terms. This is a project interpretation, not written
redistribution permission. Reviewed mappings remain tracked; bulk endpoint tables,
generated catalogs and the separately unlicensed locator remain locally rebuilt
inputs. [Source provenance and setup](../coppersushi/config/element-catalog/README.md#sources-and-educational-use).

## [2026-11-05] decision | Native API comparison in architecture review

Verify supported APIs in the pinned dependency version and state behavior tradeoffs before endorsing custom integration code. The observed review gaps are recorded in [rule provenance](rule-provenance.md).

## [2026-11-05] decision | Map ownership for animated effects

Recorded [the shared camera/layer ownership limitation](copper-sushi-app.md) behind the custom selection overlay and independent-layer redraw problems. Native static strokes are simpler but lose the electric filaments; the animated appearance remains the chosen tradeoff.

## [2026-11-06] query | Native camera ownership for electric decoration

The camera review reproduced electricity hidden after an initial programmatic fit and identified drift under rotation/inertial movement. Plotly's progress and completion forwarding does not cover the full native camera lifecycle. [Map rendering direction](copper-sushi-app.md#map-rendering-direction) records why native projection/event observation removes the copied camera, and why the remaining private acquisition is evidence for direct map ownership rather than a need to change UI frameworks.

## [2026-11-08] query | Historical JAO monitoring names

[Monitoring probes](literature/jao-core-publication-handbook.md#monitoring-labels) and JAO's rename notice establish that historical `Shadow Prices` receipts identify the Active FB publication. The missing new label on 2025-11-05 was a compatibility problem in the publisher's readiness check, not evidence that JAO failed to publish the constraints.

## [2026-11-09] query | June alpha and monitoring gaps

[Controlled source probes](jao-availability.md#historical-gaps) confirm missing alpha on June 2–9 despite Received monitoring statuses, and complete June 11 net-position data without its monitoring receipt. Alternate time windows and neighboring-day controls rule out the tested date-filter explanations. No safe substitute source was found; both gaps remain publication blockers.

## [2026-11-09] query | Polish cap comparison during the June gap

[The June consistency check](country-import-export-caps.md#poland-validation) found 81 of 768 Core positions outside published Polish allocation bounds, with fresh limits matching retained evidence. Cap binding cannot be established from this comparison. Alpha is separately required by normalized physical-constraint attribution across Core.

## [2026-11-09] decision | Accept nine unavailable June days

[Historical coverage](jao-availability.md#historical-gaps) accepts June 2–9 and June 11 as unavailable. End recovery investigation; finish and verify the other 352 requested days. Missing inputs remain missing, and these accepted gaps do not block extending the supported historical window.

## [2026-11-12] ingest | Core day-ahead fourth-amendment explanatory document

Added a [source digest](literature/core-da-ccm-fourth-amendment-explanatory-document.md) and linked it from the country-cap analysis and 2018 explanatory note. Kept the source rationale separate from evidence about an individual limit and from operational coverage.

## [2026-11-12] query | Safeguards and debate on Polish allocation constraints

Filed the [binding safeguards](literature/core-da-ccm-allocation-constraint-safeguards.md) and [CREG critique](literature/creg-core-market-coupling-first-100-days.md). The [country-cap page](country-import-export-caps.md#safeguards) connects them with the EU Council’s 2026 concern and Poland’s regulator recommendations. Distinguishes permission for the mechanism from evidence supporting an individual limit.

## [2026-11-12] ingest | PSE Q4 2025 allocation-constraint assessment and oversight evidence

Read the PDF embedded in JAO’s quarterly Word annex and filed its [simulation results and limits](literature/pse-allocation-constraints-q4-2025.md). Added [oversight evidence](literature/core-da-ccm-allocation-constraint-safeguards.md#oversight) from URE’s full assessment and the Central Europe consultation. Public review and recommendations do not establish independent replication or completion of all alternatives.

## [2026-11-12] query | Polish export caps and reserve evidence

Started an interval-level investigation. November 13 evening export caps coexist with later PSE reserve surpluses; pre-auction upward procurement matches published requirements for 19:00–20:00. Original morning cap inputs remain missing. Preserved public response snapshots and distinguished this export-side question from Q4 2025 import-side curtailment findings.

The same-hour comparison for November 10–12 also shows filled upward procurement, but much smaller afternoon operational margins. The explanatory document says procured capacity should be withheld from day-ahead energy offers; an unfilled-auction explanation does not fit these sampled evening procurement volumes.

## [2026-11-13] ingest | ACER integration monitoring 2026

Read section 2.4.4 after the public LinkedIn reference. It confirms material cap effects, but its premise of no pre-day-ahead reserve procurement conflicts with URE’s reform account and actual publications. Preserved this contradiction without inferring motive or interval-level necessity. Full-range local collection completed with no failed days; alternative-price classification still has gaps.

## [2026-11-13] query | Export-cap activity and morning procurement

[Interval analysis](polish-export-cap-investigation.md#analysis) distinguishes active export constraints from published limits, uses strict comparisons with Poland’s three Core neighbours, and joins actual primary reserve purchases instead of afternoon forecasts. The shared 0.11 MW publication tolerance recovers 806 active MTUs missed by a narrower threshold. Missing pre-clearing requirement versions remain explicit; total procurement sufficiency does not prove physical deliverability.

## [2026-11-13] query | Polish cap reserve evidence

Separated the Polish cap source contract from pre-day-ahead procurement: independently timestamped required and purchased capacity, hourly end stamps, eligible publication versions, and the limits of comparing aggregate totals. Display uses Europe/Brussels, consistent with the market-day model.

## [2026-11-13] decision | Polish API evidence provenance

Keep source queries, fetch dates and findings in the wiki, with a caveat that refetching may return revised values. Raw API response archives are not required for this investigation.

## [2026-11-14] decision | Complete-data Polish cap analysis

Restrict all investigation populations to August 14 onward; the preceding 9,600 missing reserve comparisons form one continuous period. The 92-day cohort has complete caps, reserve pairs, neighbour prices and inferred binding classifications. Record the explicit TSO procurement-gap rationale and the 145-hour product-sum/margin cross-check, while preserving the missing original-cap-input and publication-version caveats.

## [2026-11-14] query | Polish cap magnitude

[Cap levels](polish-export-cap-investigation.md#cap-levels) separate exact zero from five positive bands. Zero covers 43.9% of the complete-data cohort; the positive-cap median is 2,645 MW. Bands describe export allowances, independently of inferred binding or reserve procurement sufficiency.

## [2026-11-14] query | Caps after full reserve procurement

The methodology explicitly includes residual demand, unit constraints and generation availability adjustments beyond procurement scarcity. These mechanisms do not establish why a particular fully procured interval had a binding cap. The investigation must identify the remaining limitation in MW and whether the original cap calculation incorporated the completed procurement.

## [2026-11-16] decision | Wiki recall and automatic writeback

The [harness decision](rule-provenance.md) makes wiki recall the conversation entry point and saves supported findings without an explicit filing request. Unsolicited agent proposals and plans remain outside the wiki; explicitly requested research records retain labelled hypotheses and evaluation plans.

## [2026-11-16] query | ACER recommendation on allocation constraints

Extended the [report digest](literature/acer-electricity-market-integration-monitoring-report.md) through paragraph 174: the section includes a general recommendation for alternatives and regulatory scrutiny, without a Poland-specific remedy.

## [2026-11-16] ingest | Public discussion of Polish allocation constraints

Recorded [Hubert Put’s post and visible comments](country-import-export-caps.md#discussion), distinguishing public opinion from the approved methodology’s rationale. Confirmed the 2028 deadline and retained the unresolved rule-comparison and causal-evidence limits.

## [2026-11-16] query | What the allocation-constraint chart measures

[Chart interpretation](country-import-export-caps.md#discussion) separates residual-load forecasts and cross-border limits from reserve procurement and balancing activation. The chart does not test the post’s reserve-exceedance claim.

## [2026-11-16] query | PSE activation versus reserve procurement

Verified public [activation and covered-demand feeds](polish-balancing-capacity-procurement.md#activation) for the November 13 procurement case. Recorded quarter-hour alignment, distinct aFRR volumes and the limits of comparing them with morning purchased capacity.

## [2026-11-16] query | Reserve activation resolution

Distinguished interval-average MW from dispatch peaks and documented ENTSO-E's four-second exchange and one-minute imbalance publication contracts in [Polish balancing capacity procurement](polish-balancing-capacity-procurement.md#resolution). A high-resolution Polish reserve-dispatch series remains unverified.

## [2026-11-16] ingest | PSE diagnosis of balancing incentives

Recorded PSE's July report proposal for stronger imbalance-pricing incentives and its portfolio example in [Polish balancing capacity procurement](polish-balancing-capacity-procurement.md#incentives), separating operational evidence from proof of export-cap necessity.

## [2026-11-16] query | Polish imbalance settlement prices

Verified public CEN settlement-price records and distinguished them from forecasts and balancing-offer prices in [Polish balancing capacity procurement](polish-balancing-capacity-procurement.md#prices).

## [2026-11-16] ingest | Full PSE July commercial-balancing report

Read all 40 pages and visually inspected the charts. The [digest](literature/pse-commercial-balancing-july-2026.md) separates the surplus/curtailment reserve claim from shortage/import evidence and identifies assumptions behind PSE's estimated financial losses.

## [2026-11-16] query | Imbalance prices versus Polish export limits

Recorded the complete 8,836-quarter descriptive join, conditional price distributions and mobile explainer in the [export-cap investigation](polish-export-cap-investigation.md#imbalance-prices). Positive price spikes are more frequent at zero limits; this does not establish causation or cap necessity.

## [2026-11-16] decision | Euro percentile comparison

The [imbalance-price explainer](polish-export-cap-investigation.md#imbalance-prices) uses euros throughout, with a disclosed fixed ECB conversion, and daily interquartile boxes with median and full-range whiskers instead of open/close candles. The illustrative high-price threshold is €500/MWh.

## [2026-11-16] query | Balancing stress episodes and export-cap overlap

The [episode analysis](polish-export-cap-investigation.md#imbalance-prices) distinguishes price gaps from absolute tails, persistence from energy volume, and surplus from shortage using SK. The dominant direction depends on the cutoff. October 16 provides a concrete surplus/binding-export-cap overlap; the deepest negative-price episode does not. Recorded the distinction between contracting balance and net settled imbalance energy in the [source contract](polish-balancing-capacity-procurement.md#episodes).

## [2026-11-16] ingest | Full Stępień balancing interview

Read the complete available Polish auto-generated transcript of the [March 24 interview](literature/pse-stepien-commercial-balancing-podcast.md), which predates the July report. Added the organisational-adaptation diagnosis, consumer cost channels, predictable alpha proposal and an explicitly upward PICASSO scarcity account; retained the expert-opinion disclaimer and absence of an export-cap necessity test.

## [2026-11-16] query | Imbalance liability and consumer pass-through

Clarified [BRP settlement liability versus ultimate consumer cost](polish-balancing-capacity-procurement.md#incentives): tariff recovery does not replace BRP financial responsibility; the podcast does not establish contractual marginal pass-through.

## [2026-11-16] ingest | Polish cap extension evidence

Recovered quantitative [procurement-shortfall charts](literature/core-da-ccm-fourth-amendment-explanatory-document.md#figures) omitted from the earlier digest. Traced the [extension decision](literature/core-da-ccm-allocation-constraint-safeguards.md#oversight): joint Core proposal, regulator agreement on Polish caps, and brief published ACER reasoning with additional hearing material not retrieved.

## [2026-11-16] query | ACER extension sign-off and missing submissions

Traced [sign-off and public-file limits](literature/core-da-ccm-allocation-constraint-safeguards.md#sign-off): Zuleger signature, July Board approval without recorded comments, background links returning the final decision, and unretrieved hearing/AEWG material. No individual technical reviewer or negligence established.

## [2026-11-16] query | Interval-level cap reporting duties

Clarified [transparency obligations](literature/core-da-ccm-allocation-constraint-safeguards.md#transparency): binding-interval security/economic analysis in quarterly reports, monthly underlying data to regulators, public-data limits, complete regulator versions and URE request authority.

## [2026-11-16] query | Public assessment search and reporting trigger

Checked [JAO report availability](literature/core-da-ccm-allocation-constraint-safeguards.md#public-reports) and [calendar-quarter lower bounds](polish-export-cap-investigation.md#reporting-threshold) from the explainer: inferred binding export duration alone exceeds 0.1% in both Q3 and Q4 2026.

## [2026-11-16] query | Verified tracked cap shadow prices

Checked all 2,262 binding export intervals against the application's cap dual: every value is positive, with zero classification mismatches. Corrected the [reporting-threshold discussion](polish-export-cap-investigation.md#reporting-threshold) to recognise that the shadow-price condition is already included.

## [2026-11-16] query | Expanded Q3 report search

Confirmed the live JAO DA index still ends at Q4 2025 after wider source and filename searches; distinguished newer ID/KPI reports and calculated the Q3 six-week deadline as 11 November. [Search findings](literature/core-da-ccm-allocation-constraint-safeguards.md#public-reports).

## [2026-11-16] query | Earlier-2026 allocation-constraint reporting

[Public-report search](literature/core-da-ccm-allocation-constraint-safeguards.md#public-reports) now distinguishes available March 2026 cap-use statistics and monthly KPIs through August from the still-unlocated 2026 DA security-effectiveness annexes.

## [2026-11-16] ingest | 2025 allocation-constraint assessments

[All four 2025 quarters](literature/core-da-ccm-allocation-constraint-safeguards.md#2025-reports) exceeded the non-zero-shadow-price threshold, verified from the published spreadsheets. The reports price curtailment alternatives but do not compare broader reserve/market reforms. Q3’s displayed costs contradict its claim that costs exceed the Core surplus gain.

## [2026-11-16] query | Public criticism of Polish price insulation

[Public criticism](polish-export-cap-investigation.md#public-criticism) links Schoutteet's 2023 commentary, ACER's February 2025 findings and BiznesAlert/Montel coverage; distinguishes documented price insulation from an unproven deliberate-abuse motive.

## [2026-11-16] query | Oversight complaint routes

Verified [URE, ACER and European Ombudsman routes](literature/core-da-ccm-allocation-constraint-safeguards.md#contacts), separating national oversight, EU-agency administration and document access.

## [2026-11-17] ingest | Regulator social announcements

[URE and ACER LinkedIn posts](country-import-export-caps.md#regulator-posts) confirmed in Chrome: URE directly promotes its cap assessment; ACER promotes the integration report without Poland-specific discussion in the inspected posts. X coverage remains incomplete.

## [2026-11-17] ingest | Direct regulator post links

Saved the verified [ACER launch permalink alongside URE’s assessment announcement](country-import-export-caps.md#regulator-posts) for later reference.

## [2026-11-17] query | Export-cap comparison through November 17

Extended the [cap/procurement comparison](polish-export-cap-investigation.md#extension) using complete retained public snapshots after direct JAO timeouts, with a full-day overlap reconciliation. The updated binding cohort remains mostly without an aggregate procurement shortfall.

## [2026-11-17] decision | Public article cache

[Article-cache](copper-sushi-app.md#article-cache) records the agreed best-effort invalidation tradeoff, native Ghost event coverage, missing POST retries and stale-serving constraints. Origin recovery remains independent.

## [2026-11-17] decision | Architecture labels

[Diagram provenance](rule-provenance.md) records the clarified technology and deployment-location labels after the purge endpoint’s runtime was unclear in review.

## [2026-11-17] decision | Wrangler access discovery

[Rule provenance](rule-provenance.md) records the repeated token-first stumble and the root harness pointer to the owning Wrangler browser-login workflow, with explicit working-directory and installation-prompt guidance.

## [2026-11-17] query | Live article-cache verification

[Article-cache](copper-sushi-app.md#article-cache) now records verified public cache hits, native Ghost invalidation, expired-cache fallback during an isolated 502 and fresh content after recovery. Completed rollout scope no longer needs a spec.

## [2026-11-17] decision | App web analytics

[App analytics](copper-sushi-app.md#analytics) uses a manual Cloudflare beacon while
retaining CloudFront hosting; proxying is not required for browser measurement.

## [2026-11-17] query | Ghost indexing configuration drift

The live Ghost proxy retained search-index exclusions absent from the active repository template; their preservation existed only in uncommitted work in the archived checkout. A full template replacement would drop that behavior. The [hosting runbook](../121gigawatts/hosting/README.md#configure) owns the server-local input and configuration boundary.

The failure was leaving that known drift unresolved after a successful live patch.
The existing deployment entry point now leads to explicit
[source/live reconciliation](../121gigawatts/hosting/README.md#deployment-reconciliation),
including concurrent changes and post-apply comparison. [Provenance](rule-provenance.md)
records the single incident without inventing repeated evidence for a new rule.

## [2026-11-18] decision | Proportionate PR defenses

Refined the existing complexity review questions to weigh failure likelihood, impact and recovery cost against defensive complexity; see [rule provenance](rule-provenance.md).
## [2026-11-17] query | Browser monitoring readiness

The pinned Plotly Mapbox completion promise waits for native map loading, so monitoring can use the existing render lifecycle. CNEC calendar availability can request an unpublished day before the selected day; request order does not establish selection. The [map-rendering discussion](copper-sushi-app.md) and [monitoring runbook](../monitoring/README.md) own the readiness and failure-policy findings.

## [2026-11-18] decision | Pragmatic delegation trial

The user approved a trial of delegation and model selection; [rule provenance](rule-provenance.md) records the single observed incident and the explicit override of the repetition bar.

## [2026-11-18] decision | Review model selection

The delegation trial now prefers Astra for reviews when quota headroom and observed usage trends support it; see [rule provenance](rule-provenance.md).

## [2026-11-18] decision | Local quota history

Quota-aware delegation uses an account-separated local history outside git, recorded only during existing quota checks. The helper returns observations for agent judgment rather than forecasting consumption; see [rule provenance](rule-provenance.md).

## [2026-11-18] decision | Quota trend coverage

Quota routing uses a computed current-window summary with explicit observed coverage rather than a fixed count of recent readings; see [rule provenance](rule-provenance.md).

## [2026-11-18] decision | Quota sampling

Quota history records meaningful usage or state changes and hourly observations when a check occurs. Every summary includes the live reading even when no row is added; the CSV remains append-only. See [rule provenance](rule-provenance.md).

## [2026-11-18] query | Homepage image competition

[Controlled comparisons](copper-sushi-app.md#hero-loading) separate thumbnail source sizing from request scheduling. Hero-first loading improves the tested hero paint time; resizing alone has little effect. Source inspection confirms the VR thumbnail is limited by its original resolution.

## [2026-11-17] decision | Export-cap page boundary

The [app](copper-sushi-app.md#export-cap-investigation) records the agreed static-page
composition, separate embeds, shared map/table selection and fixed graphic denominator.

## [2026-11-19] query | Polish export shadow price

Reconstructed the [20 November cap effect](polish-export-cap-investigation.md#november-20) from three Core border spreads and checked reserve procurement.

## [2026-11-19] ingest | Downward procurement during binding imports

[Directional PSE evidence](polish-balancing-capacity-procurement.md#downward) establishes the shortfall split for confirmed import-cap quarters.

## [2026-11-20] query | Critical Elements publication failure

The [publication incident](jao-availability.md#evidence) exposed an empty Polish alternative-price feed, a reduced JAO page-size limit and incomplete zonal prices.

## [2026-11-20] query | Missing Core prices

Checked the [upstream price source and Slovak settlement-price reconstruction](electricity-maps-api.md#price-spreads) for the four zones affected by the publication gap.

## [2026-11-19] query | Cloudflare analytics and diagnostic billing

Recorded [which Cloudflare charges apply to the app and how to interpret its traffic reports](copper-sushi-app.md#analytics).

## [2026-11-23] ingest | Operating a day-ahead forecast

[Operational forecasting cases](price-forecasting/operational-forecasting.md) distinguish the primary model’s score from what the service delivered by the decision deadline.

## [2026-11-23] ingest | Forecast design review

The [design principles](forecasting-system-design.md) connect operational evidence to checks a reviewer can perform on a specific stack revision.

## [2026-11-23] decision | Forecasting system design

[Agent-driven forecasting design](forecasting-system-design.md) starts from the consumer decision across markets and fundamentals. The DE–LU replay is its worked example.

## [2026-11-23] decision | Forecast issue and scoring

The [forecast design walkthrough](forecasting-system-design.md) tests whether a consumer can retrieve an edition before its outcome exists.

## [2026-11-23] ingest | Attributing forecast gains

The [matched day-ahead editions](price-forecasting/energy-arena-benchmarks.md#paired-week) show why comparing scores at two cutoffs cannot isolate the value of fresher inputs.

## [2026-11-23] query | Forecast release evidence

The [prices-only baseline](price-forecasting/operational-forecasting.md#pipeline-triggers) distinguishes accepting a measured experiment from approving a model for issuance.

## [2026-11-23] decision | Forecast automation scope

Recorded the [foundation boundary and conditions for revisiting delivery and training automation](price-forecasting/forecast-infrastructure.md#automation-scope).

## [2026-11-23] decision | Evidence at the forecast cutoff

A late collector receipt cannot establish earlier availability on its own. A daily price refresh needs complete coverage on the dates used by the forecast. [Point-in-time and price contracts](price-forecasting/data-sources.md#point-in-time).

## [2026-10-09] ingest | First quantile forecast evaluation

The fixed baseline improves weighted interval score against its distributional reference, while both nominal uncertainty bands under-cover. Weather accounts for the headline gain; adding demand does not improve the weather-only headline score. Further quality experiments and prospective evidence need a separate continuation decision. [Result and limits](price-forecasting/evaluation.md#result).

## [2026-10-20] ingest | Retrospective forecast diagnostic review

Recorded the reviews on #105 and #112 in MLflow research record `5136923c77484ace8c98dac6f843e308`, with six linked, unselected candidate proposals. Preserve the accepted baseline; no experiment was launched. Reviewer-reported diagnostics remain attributed rather than presented as newly reproduced results. [Research record and direction](price-forecasting.md#research).

## [2026-11-23] query | Historical German demand revisions

The [demand source audit](price-forecasting/data-sources.md) recovered the four inputs to the country forecast for seven of 57 previously excluded training dates. All 672 reconstructed quarters passed the historical cutoff.

Selected the [price-history and calendar baseline](price-forecasting/research/prices-only-baseline.md) on 2026-11-23. The demand audit remains research evidence. The autumn replay remains invalid.

## [2026-10-20] migration | Wiki research planning and MLflow execution evidence

Migrated the baseline rationale, October 20 review and six candidate proposals to the [research index](price-forecasting/research/index.md). The index recommends diagnostics first without selecting or executing it. Eight written-only MLflow records are recoverably archived; actual executions retain their IDs/statuses, readable names, and retrospective baseline/review evidence. Accepted prediction, model and manifest artifacts are unchanged.

## [2026-10-20] decision | Forecast architecture ownership

The forecast frontend “How it works” owns the architecture explanation, with readable stages and connections in `forecasts/web/pipeline.json`. The wiki retains scientific contracts and decisions; README owns commands and links. [Product overview](price-forecasting.md#architecture).

## [2026-11-24] decision | Forecast design and review

Adopted the [forecasting system design principles](forecasting-system-design.md#principles) for repository forecast changes.

## [2026-11-24] decision | Explainer visual identity

Recorded the [shared theme for Copper Sushi explainers](rule-provenance.md).

## [2026-11-24] query | November 20 cleared-price recovery

The [Electricity Maps incident replay](electricity-maps-api.md#price-spreads) measured how later direct observations changed agreement with final Slovak settlement.

## [2026-11-24] query | Midnight price discrepancies

The [four-zone comparison](electricity-maps-api.md#price-spreads) traced all twelve disputed values to the raw responses and checked them against ENTSO-E’s day-ahead series.

## [2026-11-25] query | Input availability and actual forecast use

Distinguished S3 publication, publisher read-back and forecast input lineage in the [storage selection principle](price-forecasting/forecast-infrastructure.md#selection-principle).

## [2026-11-25] query | Market edition replay

Recorded how table versions and historical feature joins relate to [reader-visible market editions](price-forecasting/forecast-infrastructure.md#edition-replay).

## [2026-11-25] query | Archive publication timestamps

Recorded the [service-generated timestamps](price-forecasting/forecast-infrastructure.md#edition-replay) available for raw and validated writes.

## [2026-11-27] query | Replaying an issued forecast

Distinguished reproducing a saved forecast from [reconstructing at its deadline](price-forecasting/forecast-infrastructure.md#selection-principle) when an input changes between issuance and the deadline.

## [2026-11-27] ingest | Agent harness engineering

Linked five primary-source digests through [Agent harness engineering](https://github.com/zoltanmaric/coppersushi/blob/9c0f90fbf0176965a8589242a4e083dcc1ccac31/coppersushi-wiki/agent-harness-engineering.md), covering tool design, multi-session work and evaluation.

## [2026-11-27] decision | Consulting harness principles

Recorded the [ablation exception](rule-provenance.md) for requests to improve how agents work.

## [2026-11-27] decision | Training price evidence

Recorded [historical fallback and cutoff rules](price-forecasting/forecast-infrastructure.md) for monthly training.

## [2026-11-28] ingest | Production feedback for coding agents

Added three November engineering reports to [agent harness engineering](https://github.com/zoltanmaric/coppersushi/blob/9c0f90fbf0176965a8589242a4e083dcc1ccac31/coppersushi-wiki/agent-harness-engineering.md#production-feedback).

## [2026-11-28] query | Review delegation

Recorded the [fresh-chat comparison](agent-harness-engineering.md#review-delegation) and its sample-size limit.

## [2026-11-28] query | Merge review handoff

Recorded the [unprompted merge decisions](agent-harness-engineering.md#forecast-handoff) on defective and approved revisions.

## [2026-11-28] query | Forecast engineering handoff

Recorded the [newcomer handoff trial](agent-harness-engineering.md#forecast-handoff) and its inference limits.

## [2026-11-28] decision | AWS forecast authority

The [AWS replay](price-forecasting/forecast-infrastructure.md#cloud-execution) reproduced the November 24 local prices through a versioned monthly fit and a dated S3 read. Live delivery requires a separate, on-time reader receipt.

## [2026-11-28] decision | DE–LU publication deadline

The [forecast contract](price-forecasting/germany-luxembourg.md#contract) sets 11:15 Berlin time for the completed forecast. Input eligibility closes at 11:00. Both times apply on the preceding day.

## [2026-11-28] decision | Immutable forecast workflow releases

The [forecast execution design](price-forecasting/forecast-infrastructure.md#cloud-execution) records what keeps the scheduled Batch image fixed through later Metaflow deployments.

## [2026-11-28] ingest | Kpler day-ahead power forecasting

[Methodology and ranked feature candidates](price-forecasting/research/kpler-day-ahead-features.md) connect Kpler’s next-day model and morning revisions to experiments possible at the DE–LU issue cutoff.

## [2026-11-29] query | SMARD weekly file availability

Recorded the Sunday observation for the [Germany–Luxembourg price feed](price-forecasting/data-sources.md).

## [2026-11-29] query | Critical Elements day navigation

Traced the transient alert to [map layer removal](copper-sushi-app.md) during a delivery-day switch.

## [2026-11-30] query | Shared agent instructions

Recorded [when Claude Code loads AGENTS.md directly](agent-harness-engineering.md#project-instructions).

## [2026-11-30] decision | Wiki skill ownership

Recorded [which wiki instructions come from Zaprega and which Copper Sushi maintains](agent-harness-engineering.md#project-instructions).

## [2026-11-30] decision | Shared harness knowledge

Use [Zaprega’s harness engineering](https://github.com/zoltanmaric/zaprega/blob/8e224228fe1a710bdf30ea8b08f472ce7d9245d3/zaprega-wiki/harness-engineering.md) for the shared method. The [local evidence](agent-harness-engineering.md) preserves the browser incident, delegation trials and forecast handoff results.

## [2026-11-30] decision | Shared ML release guidance

The [forecast design guide](forecasting-system-design.md#principles) links to Zaprega for run provenance and release checks. Copper Sushi owns issue-time eligibility and replay of published editions.

## [2026-11-30] adoption | Shared PR workflow

Recorded [ownership of the pull-request skills and local workflow](agent-workflow-design.md).

## [2026-12-01] verification | Price-feature replay

Verified the [Kedro price-feature replay](price-forecasting.md#inspecting-price-features) against the registered September 30 output.

## [2026-12-01] decision | Forecast evaluation dates

Separated the [scored delivery dates](price-forecasting/evaluation.md) from the monthly refit schedule.

## [2026-12-01] decision | Critical Elements ⚡️ publication deadline

Set the [map publication deadline](copper-sushi-app.md) to 20:50 local time on the day before delivery.

## [2026-12-02] ingest | Electricity Maps forecasting

Traced [GridCast and its predecessors](price-forecasting/research/electricity-maps-forecasting.md) from component forecasts through auction and battery evaluation. The [v5 archive contract](electricity-maps-api.md#forecast-history) distinguishes issue-time replay from historical actuals.

## [2026-12-02] query | ENTSO-E gateway timeouts

Recorded the [A44 gateway error and the archive coverage check](price-forecasting/data-sources.md#prices).

## [2026-12-01] experiment | Execute the backtest shown in Viz

The [forecast graph](price-forecasting.md#inspecting-price-features) now describes the runtime used by the local and tracked evaluation entry points on the brainstorm branch.

## [2026-12-01] decision | Forecast attribution

[Backtest quarters](price-forecasting.md#inspecting-price-features) retain the issuing fit identity across scoring and later inspection.

## [2026-12-02] review | Standalone forecast input provenance

Standalone training accepted a snapshot ID unrelated to its registered archive. The named jobs now read the backtest’s verified price snapshot. [Forecast infrastructure](price-forecasting/forecast-infrastructure.md)

## [2026-12-02] update | Forecast workflow entry points

[Price forecasting](price-forecasting.md#inspecting-price-features) identifies the three public forecast pipelines and the runbook for reproducing a quarter.

## [2026-12-02] decision | Forecast model identifiers

Recorded the [model identity vocabulary](price-forecasting.md#model-identity) and the preference for concise, descriptive identifiers.

## [2026-12-02] decision | Forecast domain terms

The forecast component owns its [terms and relationships](../forecasts/ONTOLOGY.md) alongside its README.

## [2026-12-02] verification | Forecast model version replay

The [forecast workflows](../forecasts/WORKFLOWS.md) share delivery interval and feature preparation. A pinned backtest reproduced all 26,204 recorded interval forecasts across 273 days. Restoring its nine model versions reproduced the saved rows, including their version IDs.

## [2026-12-02] decision | Evaluate saved forecast model versions

[Forecast execution](price-forecasting/forecast-infrastructure.md) distinguishes training a backtest from evaluating its saved features and model versions.

## [2026-12-02] verification | Accepted Kedro baseline

The [baseline receipt](../forecasts/reports/evaluation.json) now identifies the tracked Kedro backtest. With the same snapshot and settings, all 26,204 delivery quarters matched for raw and final CatBoost quantiles, seasonal reference quantiles, and realised prices. The overall and monthly scores and the paired comparison also matched exactly.

## [2026-12-03] verification | AWS account budget import

The [account budget](../billing/README.md) was imported into its own Terraform state. A full plan against AWS reported no changes to the budget or its email alerts.

## [2026-12-03] verification | Managed MLflow fit replay

The [forecast storage design](price-forecasting/forecast-infrastructure.md#first-stage) records the durable access requirement and the exact November 24 replay from the managed MLflow App.

## [2026-12-03] verification | MLflow release and research evidence

The [forecast storage design](price-forecasting/forecast-infrastructure.md#first-stage) records shared research tracking and version selection at issuance. The AWS replay fit, issue and independent read matched all 960 prices on November 24. Ten selected legacy executions were migrated with checksum verification. An accepted run restored 42 verified artifacts and its workflow archive.

## [2026-12-03] verification | First scheduled MLflow-backed forecast

The [forecast MLflow runbook](../forecasts/infra/aws/mlflow/README.md#live-release-evidence) records the on-time December 4 witness and exact replay from the saved model selection and prices.

## [2026-12-03] ingest | Kedro plugins in forecast workflows

Recorded how [shared Kedro plugin and validation guidance](price-forecasting/forecast-infrastructure.md#plugins) applies to the forecast stack and how the [lineage examples](price-forecasting.md#inspecting-price-features) relate to interval replay.

## [2026-12-03] update | Dated forecast fit selection and issued scores

[DE–LU operation](price-forecasting/germany-luxembourg.md#operation) records how a same-month replacement affects future issues. The [issued scoring workflow](../forecasts/WORKFLOWS.md#score-an-issued-forecast) exposes the truth join and scoring in Kedro-Viz.

## [2026-12-03] verification | Retained forecast failures

[Research history](price-forecasting/forecast-infrastructure.md#research-history) records that failed runs preserve their available outputs. The regression retrieves them after deleting the original run directory and checks both successful and failed Metaflow archival.

## [2026-12-03] verification | Portable registered forecast reference

The [managed archive-reference trial](../forecasts/infra/aws/mlflow/README.md#trial-result) recovered the same numbered registration on retry and ran its bundled request after removing the local reference. All 960 prices reproduced exactly.

## [2026-12-03] verification | Interrupted baseline evidence recovery

The [retained interrupted baseline](price-forecasting/research/baseline-review.md#execution-history) recovered 35 original files and its verified Metaflow configuration in an isolated migration. The old tracking record held only the execution manifest and log.

## [2026-12-03] verification | Replay of the pre-Pixi forecast baseline

The [accepted baseline](price-forecasting/research/baseline-review.md#execution-history) reproduced its predictions and scores through the public command using its archived pre-Pixi environment and S3 snapshot.

## [2026-12-03] decision | CI-gated adoption of Zaprega main

[Agent workflow design](agent-workflow-design.md) records the consumer-side CI gate. The updater keeps a reviewed Git diff for each adoption and the merge applies only to the tested pull request head.

## [2026-12-07] design | Market collector recovery emails

[Forecast infrastructure](price-forecasting/forecast-infrastructure.md) links the shared archive's incident contract. Recovery requires a complete edition for the same publisher, delivery date and zone. Production rollout remains pending.

## [2026-12-08] change | Repository-wide Python type checking

The locked mypy task discovers repository Python, including tests and project-owned agent tools. Mypy excludes two deliberately invalid Python inputs and vendored Python owned by Zaprega. Moto backs the receipt storage tests, and Stubber injects selected S3 errors.

## [2026-12-08] design | Forecast dataset layers

[Local forecast design principles](forecasting-system-design.md#how-we-apply-these-principles-in-copper-sushi) describe how source editions, normalized forecasts and consumer-specific datasets support training, inference and exploration.

## [2026-12-09] ingest | Altheim–Sittling circuits

[JAO constraint types](jao-constraint-types.md#altheim-sittling) matches the market asset IDs and reciprocal outage cases to TenneT's documented double-circuit overhead line.

## [2026-12-11] ingest | Day-ahead auction and price provenance

Documented [who runs the coupled auction](flow-based-market-coupling.md#who-runs-the-day-ahead-auction) and [how its Germany–Luxembourg price reaches the forecast archive](price-forecasting/data-sources.md#prices).

## [2026-12-14] design | Local preview discovery

Recorded the [Observatory preview failure](rule-provenance.md) and linked browser verification to [Local development](../README.md#local-development).

## [2026-12-15] design | Polish price delays

[Partial publication](jao-availability.md) gets faster retries during the first day and hourly checks thereafter.

## [2026-12-17] ingest | Forecast release and delivery evidence

The [operational cases](price-forecasting/operational-forecasting.md) connect [nine source digests](index.md#forecast-evidence) to input eligibility, release comparisons and delivery. The [paired replay](price-forecasting/energy-arena-benchmarks.md#paired-week) excluded one observation after the delivery week and reproduced both scores. The [forecast contract](forecasting-system-design.md) separates the input cutoff from the reader deadline. A [rollback](price-forecasting/forecast-infrastructure.md#first-stage) leaves an existing daily selection intact.
