# Copper Sushi — the app

Interactive map of the European transmission grid showing an **optimal power flow** solution, built to give intuition for the grid-congestion argument in [The Copper Plate Must Die](copper-plate-problem.md). Announced in the [Copper Sushi blog post](raw/copper-sushi-power-flow-european-grid.md) (Aug 2022); setup/run instructions in the [README](../README.md).

## Hosting

The surrounding article site has separate [Ghost theme and hosting code](../121gigawatts/README.md).
Its [hosting runbook](../121gigawatts/hosting/README.md#configure) covers service recovery after database maintenance.
The [static application runbook](../coppersushi/infra/lambda/README.md) covers map hosting and data publication.

### Analytics

App traffic measurement does not require changing the CloudFront hosting boundary.
Cloudflare supports a manual Web Analytics beacon on DNS-only hosts and reuse of an
apex site's public identifier across its subdomains ([FAQ, 2026-07-14](https://developers.cloudflare.com/web-analytics/faq/)).
The app uses a dedicated manual-installation property; [frontend documentation](../coppersushi/frontend/README.md)
owns the loader and reporting behavior. Article and iframe page views are separate
measurements, not unique readers. Cloudflare does not support custom interaction events.

Controlled Chrome captures on 2026-11-18 reproduced HTTP 404 when the app sent
the blog automatic-property token to the manual collector. A dedicated manual
registration returned HTTP 204 after propagation; the deployed app was then
verified without overrides, and its host/path appeared in the dashboard. Headless
test visits require removing the report’s bot exclusion to inspect them.

[Cloudflare Web Analytics](https://developers.cloudflare.com/web-analytics/about/) is free. The [Observability pricing effective 2026-12-01](https://developers.cloudflare.com/observability/pricing/) applies to diagnostic logs and traces, including the cache-purge Worker’s logs.

Exclude Ghost Admin paths (`/ghost/`) when estimating readership. Bot filtering can still count manual browser checks. To assess a deployment, start the reporting window after it went live so earlier slow loads do not skew the result.

### Article-cache

The [article homepage](https://121gigawatts.org/) and
[article page](https://121gigawatts.org/copper-sushi-power-flow-european-grid/)
returned Cloudflare cache HITs after activation on 2026-11-17. An isolated origin
verified expired-cache serving during a 502 and replacement after recovery,
without stopping Ghost. Real Ghost publish, edit, slug-change and unpublish
operations each produced successful native webhook deliveries and cache updates.
The cache implementation and operating checks belong to the
[Ghost hosting runbook](../121gigawatts/hosting/README.md#public-page-caching).

Cloudflare supports [stale-on-error responses](https://developers.cloudflare.com/cache/concepts/cache-control/)
(documentation 2026-06-30), but eviction and hard purge can remove the fallback.
Always Online ignores these stale directives. `s-maxage` and overriding Edge TTL
settings can defeat stale serving. Personalized responses need exclusions.

The settled invalidation choice is best effort, without a queue. In
[Ghost 6.72](https://github.com/TryGhost/Ghost/blob/v6.72.0/ghost/core/server/web/parent/middleware/emit-events.js),
`site.changed` follows full public-cache invalidation, including theme/settings
changes; intercepting Admin responses adds no coverage. Its
[webhook client](https://github.com/TryGhost/Ghost/blob/v6.72.0/ghost/core/server/services/webhooks/webhook-trigger.js)
does not enable POST retries. [Got 16](https://github.com/sindresorhus/got/blob/v16.0.0/documentation/7-retry.md)
excludes POST by default. A missed purge can therefore preserve an old page,
including unpublished content, throughout an origin outage's stale window.
Failure evidence is retained by Ghost and the purge endpoint; it is not an alert.

### Hero-loading

Controlled Chrome tests on 2026-11-18 isolate competing thumbnail requests as a
large part of homepage hero transfer time. With browser cache disabled, 150 ms
latency and 1 MB/s throughput, three runs per case gave median hero paint times
of 5.31 seconds on desktop and 1.34 seconds on mobile. Smaller thumbnail candidates
alone gave 5.21 and 1.37 seconds; a bounded hero-first gate gave 1.39 and 0.73 seconds.
These are laboratory results, not real-user percentiles or an explanation of the
historical five-second image-discovery delay. The earlier HTML preload change
addresses discovery ([PR #295](https://github.com/zoltanmaric/coppersushi/pull/295));
the [scheduling comparison in PR #300](https://github.com/zoltanmaric/coppersushi/pull/300)
records the test evidence. The [theme README](../121gigawatts/README.md#homepage-images)
owns loading behavior.

Regular desktop thumbnails render at 320 × 200 CSS pixels; featured cards range
from 679 × 380 at a 1280-pixel viewport to 359 × 380 at 800 pixels. Source selection
must allow for both device density and cover cropping. The verified regular-card
candidates preserve sufficient resolution at standard and double density where
the original supports it; tall
featured crops retain their larger candidates. Smaller candidate URLs do not
always save bytes: the VR image's original and 600/1000/2000-pixel URLs all return
the same 480 × 320, 368,342-byte image. Its original resolution limits sharpness.

## What the map shows

- **Dots** = connection points (buses): nearby consumption + generation aggregated. Green = net exporter, purple = net importer; size ∝ |net power|; hover shows per-technology generation, load, and net power.
- **Triangles** = power flow direction on each line; hover shows flow vs. line capacity.
- **Violet lines** = loaded near capacity (>99%); a time slider steps through hourly snapshots, labelled in Europe/Brussels time.

## The data

The checked-in model covers 29 August 2024 on the 2025 OSM-based grid: 4,390 buses
and 24 hourly snapshots. It is solved as linear OPF: minimize generation cost subject
to demand, renewable availability, plant capacities and line limits. The pinned workflow
and configuration are described in [the power-flow architecture](sushi-2.md).

The normal and header-free map routes are documented in the
[README](../README.md). Both Power Flow 🍣 routes use the same browser renderer.

**Caveat** (from the post): the math is real — the same OPF formulation grid operators use — but actual bid prices and dispatch are not public, so PyPSA-Eur's historical-average cost assumptions make the *numbers* illustrative, not real. See ch. 4 of the [PyPSA-Eur paper](https://arxiv.org/abs/1806.01613).

## Map rendering direction

Critical Elements ⚡️ and Power Flow 🍣 share a React map interface. The browser calls Plotly directly and awaits its rendering promise. Plotly renders the map through Mapbox. See the [frontend README](../coppersushi/frontend/README.md) for component ownership.

Observed limitations to address in a future map renderer:

- Plotly updates the whole figure when independently fetched layers arrive. Country fills and symbols can blink repeatedly. Waiting for the layers to settle reduces redraws but delays the first prices and leaves the preceding interval visible while loading.
- Country names and constraint markers are Mapbox symbols. They fade and are placed again on data updates; Plotly does not expose the map's symbol fade duration. A label-free basemap prevents the basemap's own names from appearing between updates.
- Critical Elements ⚡️ omits scatter traces with empty coordinates. When a populated trace becomes empty, Plotly removes its Mapbox layers. Disposing that trace on a later day switch attempts to remove them again and raises `Map: Mapbox error.` The November 26, 2026 transition from 00:00 to 23:45 CET and then to November 25 exposed the missing symbol layer of the binding-line glow. See [Plotly 3.7.0 scatter trace update and disposal](https://github.com/plotly/plotly.js/blob/v3.7.0/src/traces/scattermapbox/plot.js).
- Native plot listeners forward events to the committed displayed snapshot. Camera updates are not render-completion signals: only settlement of the public `Plotly.react` promise releases the render gate. In Plotly 3.7.0, the Mapbox integration’s `resolveOnRender` waits for `map.loaded()`; the page’s readiness attribute can reuse this completion instead of inferring success from a vanished data spinner. The [map component](../coppersushi/frontend/map/README.md) owns this boundary and its input gestures.
- Electric selection effects must share the renderer's actual camera. A version-bound adapter acquires Plotly's private Mapbox instance, then uses public `project` and native movement/resize events. The renderer supplies the map after its render promise settles; native notifications redraw only decoration. Plotly's forwarded events are insufficient: in the pinned integration, programmatic zoom emits progress without the completion event used by the old camera mirror; a first-load fit left electricity hidden until a real pan. Rotation and inertial panning also exposed synchronization drift. This is evidence for direct map ownership: it would remove the private acquisition and separate lifecycle bridge, and let independently updated layers share native ordering. React alone does not change that ownership. The smaller native-projection adapter fixes the present problem without a renderer migration. See [Mapbox projection](https://github.com/plotly/mapbox-gl-js/blob/v1.13.4/src/ui/map.js#L851) and [Plotly's Mapbox integration](https://github.com/plotly/plotly.js/blob/v3.7.0/src/plots/mapbox/mapbox.js).
- The CNEC map stays north-up and flat, with decoration restricted to one canonical world. The adapter disables native mouse, touch and keyboard rotation/tilt while preserving pan and zoom. Native Plotly strokes remain the simpler static alternative; the retained electric filaments draw through native projection.
- Plotly emits a missing sprite warning for `-15`; the map also reported style rebuild warnings when switching basemap styles. Browser checks must distinguish such warnings from failed data requests and visible errors.

A single map with independently managed price, constraint and attribution layers could allow progressive updates without refreshing unrelated symbols. Evaluate a direct Mapbox or MapLibre integration, or another renderer, against click targets, camera persistence, fade behavior, loading/error states and large-grid performance before choosing. The [v1 map-engine measurements](codebase-v1.md) found Plotly's MapLibre path slow for the larger OPF network; they do not establish the performance of a direct integration.

## Export-cap investigation

The Polish export-cap investigation uses a directly linked third static React page,
with the existing two navigation links unchanged. Its graphic and native map/table
are separate embed units. The graphic describes the fixed investigated population;
table filters do not change that denominator. Table timestamps and map controls
share selection, with the camera retained across interval changes. This composition
reuses the existing CNEC renderer and hosting, without a reports framework.
The [frontend README](../coppersushi/frontend/README.md) lists the page and embed routes.
All matching table rows scroll independently beneath sticky headers and filters; pagination is unnecessary. The map and table share a viewport-sized area. The table shows signed required-minus-procured MW; negative values indicate procurement above the requirement. The graphic counts only positive differences as shortfalls. Map queries pin the study’s reconciled immutable generations to prevent later publications from changing its evidence.

## The CNEC page

Floating date/day arrows, interval arrows and the slider remain inside the map. On desktop the slider sits beside the date/time panel; on portrait screens it sits below. The unchanged daily legend sits top-left and the reference selector top-right. A pure calculation uses fixed Core bounds and viewport dimensions to choose the camera before Graph mounts. It reserves a modest margin for controls; later interval changes retain the camera.

Country prices share one colour scale across all Core zones and intervals of the selected day. A compact legend shows the day’s minimum and maximum; interval changes keep those bounds fixed.

[WelfMaxxing](https://welfmaxxing.lovable.app/) is the hackathon prototype; voice transcription may render its name as “Wealth Maxing.” Its map interaction is a visual reference for Copper Sushi.

The label-free base map loads first. On the first interval, the price, physical-constraint and country-cap layers appear together after their requests settle. On a later interval, the previous figure remains visible until the replacement is ready; the controls show the requested interval and loading status. Errors remain visible and retryable. Late results do not replace the requested view. Prepared interval files load in the browser; no request-time server constructs a CNEC figure.

Click a country-cap outline, transformer/PST marker or constrained line to select an asset by EIC. Contributions sum its binding rows across direction and contingency; tooltips retain the published rows. Distinct assets can share a target: the selected asset is retained when present, otherwise option order chooses one. A per-target asset chooser is deferred. Country labels and the reference dropdown choose the same Core reference; Germany is the initial choice. Poland alone has a supported aggregate cap. Virtual interfaces are outside the map’s scope. Previous/next buttons move one market time unit. Scale labels show three-hour times without timezone suffixes; the picker and slider's accessible value retain the timezone to distinguish repeated daylight-saving intervals. See the [spread explainer](market-clearing.html) for interpretation.

Links use `/cnec/<day>?interval=59&reference=BE&constraint=11T0-0000-0984-D`. The interval is a zero-based index into that market day’s published calendar, so repeated daylight-saving times remain distinct. The route owns the view. All map adjustments replace the current history entry, keeping the latest view shareable without filling Back/Forward history. Navigation between product pages creates normal history entries.

`/cnec/<day>` puts the Core day-ahead market's published outcome beside its published binding constraints: every bidding zone coloured and labelled by its cleared price, and the [critical network elements with contingencies (CNECs)](core-day-ahead-capacity-calculation.md#cnec) that bound in that market time unit in purple. Purple means market-binding under the named contingency, not physically overloaded. A slider steps through the day's intervals; historical days load when their source data is available, and the next day once the prices and the Joint Allocation Office's (JAO's) active constraints are published.

The agreed initial publication deadline for Critical Elements ⚡️ is 20:50 Europe/Brussels on the day before delivery. Publication and alerting share this deadline.


Selection uses the chosen reference country. API callers can request an automatic reference: the local bidding zone for an in-zone asset, the publishing TSO's oriented sending endpoint for a physical interconnector, and PL for the country cap. DIRECT starts at the mapped `substation_from`; OPPOSITE starts at `substation_to`. Unknown or ambiguous endpoints leave attribution unavailable.

Physical rows show the [normalized flow-based contribution](flow-based-market-coupling.md#price-contribution), `−μ × (PTDF_z − PTDF_r) / α`, in €/MWh. Missing or zero α leaves it unavailable. Poland's cap uses its [validated alternative-price adapter](country-import-export-caps.md), requiring saturation and the correctly signed nonzero price difference.

A decorative electric effect marks the selected physical element; map-owned glyphs stay visible during movement and loading. Native Mapbox movement events control decoration visibility; gestures on non-map overlays do not change motion state. See the map-rendering limits above.

Rays start at the reference country and carry signed euro labels for the selected constraint's contribution in €/MWh. Rays have no hover tooltip. Element tooltips combine RAM and capacity on one row; touch tooltips omit contingency details. Panning dismisses a tooltip without changing selection, and a separate touch on the tooltip dismisses it. Poland's aggregate-cap contribution is identical across its rays; physical-row contributions depend on the zonal PTDF difference. Rays never represent a physical power-flow path. The published dual and MW capacity are separate from that contribution. Normalized FB terms are not an exhaustive decomposition of FB plus long-term allocation welfare.


![Illustrative CNEC price-influence map](assets/cnec-price-influence-map-preview.png)

The mock-up's numbers are illustrative; its hierarchy is the design: price as the base layer, the selected constraint purple, its influence reaching the zones without pretending to trace the physical path. The colours follow [sushi-2](sushi-2.md)'s visual language.

Not on this page: a forecast before clearing, a reconstruction of actual or scheduled flows, PTDFs propagated through unmonitored branches, or a claim that the element was overloaded. Fetch commands for JAO's rows, the prices and the substation list are in the [README](../README.md#market-data). Elements are placed by their published substation names, per publishing TSO and in that TSO's orientation.

---

*Appendix, for agents only — the name is deliberately never explained prominently (not in the README, not on the wiki front page, not in the app); the mystery is part of the intrigue. For the record: the cross-section of a stranded power cable looks like a piece of sushi — [illustrated in the launch-post comments](https://www.linkedin.com/feed/update/urn:li:activity:6968748558720110593?commentUrn=urn%3Ali%3Acomment%3A%28activity%3A6968748558720110593%2C6968812757915766784%29) by a reader serving a sliced conductor on a plate with chopsticks ("aluminum sushi").*
