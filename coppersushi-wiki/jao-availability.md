# JAO availability and response retention

When only Polish alternative prices are missing, Critical Elements ⚡️ publishes the day with warnings. The [publication workflow](../coppersushi/infra/lambda/README.md#daily-publication) checks more often for 24 hours after it first detects the gap.

## Evidence

On **2026-11-20** shortly after midnight CET, the Critical Elements default
view could not load the new market day. A direct probe of JAO's
[Polish alternative allocation feed](https://publicationtool.jao.eu/crossCCR/api/data/DA_PL_AC)
returned zero rows for that day. Alpha, allocation constraints and net positions
each returned 96 rows. The preceding publication workflow timed out on incomplete
attribution. The page shell and the preceding day's manifest still returned 200.

On **2026-11-03**, the Grid Constraints view failed while fetching JAO Core
`activeFbConstraints`, before the electricity-price fetch. The public endpoint and
Publication Tool root returned HTTP 503 from independent clients. The body was a
generic HTML “Service Unavailable” page, with no cause or recovery estimate.

Observed timestamps (CET, UTC+1):

- First recorded application failure: **11:28:13**; another at **11:30:50**.
- Direct probe at **11:30:45**: API and publication-site root returned 503.
- Direct probe at **11:54:07**: root, `/core`, and the same API query returned 200;
  the API response had JSON content type. This confirms HTTP recovery, not a full
  data-completeness audit or proof of continuous health afterward.

The seven-day log search found no earlier recorded 503. Requests were not continuous
monitoring: neither the outage's start nor its exact duration is established.
The 26 minutes between first failure and confirmed recovery are an observation
window, not a measured outage duration.

[JAO's November 2 notice](https://www.jao.eu/news/delay-publication-publication-tool-data-3)
reported delayed publication for that business day due to a technical reason.
It does not prove that November 3's 503 was the same incident. Nordic-specific
availability notices do not establish Core availability.
[IsItDownRightNow](https://www.isitdownrightnow.com/publicationtool.jao.eu.html)
reported UP when inspected after the failures, but its “last down more than a week
ago” result missed this observed incident. No usable crowdsourced start time was found.

### Rate-limits

[JAO's October 1, 2025 access notice](https://www.jao.eu/sites/default/files/news_media/PuTo%20Communication.pdf) specifies **100 requests per minute per user or IP address**. It also recommends checking monitoring/metadata endpoints for freshness before large data requests. The quota must be budgeted across concurrent callers, not separately for each worker.

The historical backfill CLI uses **90 request starts/minute**, up to four concurrent attribution feeds and shared HTTP 429 backoff/retries (decision 2026-11-08). It lowers its shared rate by 20% after each 429, down to 40/minute; workers wait for the common cooldown. Other consumers keep the following conservative policy.

For other bulk queries, use the project's empirically successful conservative pace: **at most 40 request starts/minute, spaced 1.5 seconds apart in aggregate**. The [annual audit](jao-constraint-types.md#active-audit) completed 549 requests at that pace without rate limiting. This is operational guidance, not a separate JAO limit or a guarantee when other clients share the IP. The shared `_get` helper enforces this pace across threads within each process. HTTP 429 establishes a shared cooldown from `Retry-After` (seconds or HTTP date), or 60 seconds when absent or invalid; queued requests fail promptly during cooldown. The failing response still propagates as an error. Separate processes and other clients sharing the IP need coordination outside this limiter.

On 2026-11-03, an unpaced four-worker Polish-feed sweep received 100 successful responses followed by HTTP 429 responses. The probe saved status/errors but not the 429 headers or bodies, so whether JAO supplied `Retry-After` is unknown. After a 65-second cooldown, 12 retries succeeded before the sweep was stopped. For future 429s, retain and honor `Retry-After` when present; otherwise back off at least a minute before resuming conservatively. Do not count a 429 as an empty dataset. The notice does not specify the rate-window algorithm or reset headers.

## Cache

As inspected on **2026-11-03**, the app already supports private S3 persistence:
[`cache.py`](../coppersushi/pipelines/data_sources/cache.py) stores compressed bundles under
`cache/v1/` when `COPPERSUSHI_CACHE_BUCKET` is configured. The Lambda configuration
sets that variable. [`jao.load_active_day`](../coppersushi/pipelines/jao/data_sources/publication.py)
tries local files, then S3 on missing files, validates the tables, fetches if needed,
and publishes the validated result. Viewed-hour line-location bundles also use S3.
These are derived tables, not a versioned archive of raw HTTP responses.

This incident did not establish why the affected requests lacked usable cached
inputs. Check deployed configuration, cache keys, object presence and validation
failures before concluding that S3 caching is absent or broken.

## Retention

The [market data archive](../coppersushi/pipelines/market_data/README.md) records
raw JAO price-spread polls, including failures. Critical Elements ⚡️ can resolve an
eligible missing price from an absolute anchor and signed spreads for the same
interval. Its private decision records identify each selected edition or missing
zone interval. The other JAO attribution feeds use the derived caches above.
See [publication and recovery](../coppersushi/pipelines/cnec/README.md).

For any additional JAO feed brought into the archive, preserve these properties:

- Key responses by endpoint and normalized parameters, including the requested
  delivery interval; keep retrieval time, schema/adapter version and content hash.
- Retain the last validated success when a refresh fails. Do not replace it with
  a 5xx HTML body, an incomplete result, or an invalid payload. Preserve revisions
  where JAO republishes inputs.
- Reuse matching cached inputs with explicit freshness/provenance. Do not silently
  show a different delivery day as if it were the selected day.
- Decide fetch-ahead coverage and retention limits: on-demand caching cannot serve
  a day that has never been fetched. Record last successful upstream fetch and
  cache-hit/miss reasons so future outage bounds are easier to establish.
- Keep response bodies outside the public repository and restrict storage access;
  apply the source's applicable retention/reuse terms.

See [the app architecture](sushi-2.md) and the
[external-service outage procedure](../.agents/skills/service-outage/SKILL.md).

## Historical-gaps

A published day can still have incomplete Polish attribution. Check interval warnings even when the manifest has no partial flag. Replaying the same feeds cannot clear the [May and October 2026 position mismatches](country-import-export-caps.md#historical-position-mismatches).

Probes on **2026-11-09** distinguish two source inconsistencies:

- **2026-06-02–09:** Core `alphaFactor` returns HTTP 200 with empty `data`,
  `rejected=false` and no messages for every delivery day. Monitoring on June 2
  and June 9 nevertheless marks `Alpha factor from MCP` Received. Two-day windows
  June 1–3 and June 9–11 return 96 rows belonging only to the neighboring complete
  June 1 and June 10 delivery days. A UTC-calendar-day query and a quarter-hour
  query on June 2 are also empty. June 2 active constraints contain no alpha field.
  No attribution bundles for June were present under the private derived-cache
  prefix when checked; local June 2–9 attribution caches were absent. These days
  remain blocked; missing alpha must not become 1 or an interpolated value.
- **2026-06-11:** Core `netPos` returns 96 records that validate and exactly cover
  the delivery-day quarter-hours, but the `Net Position` monitoring entry is absent.
  A two-day monitoring query confirms the same missing entry. This is a receipt
  gap, separate from the alpha gap; the publisher retains its receipt requirement.

Queries use market-midnight UTC bounds at `/core/api/data/{endpoint}` and
`/core/api/system/monitoring`. A ten-day alpha query returns HTTP 400 explicitly
limiting the requested range to two days; the controls above respect that limit.
Successful empty responses are source observations, not failed HTTP requests or
proof of zero-valued alpha. Raw probe bodies and headers remain in ignored local
research artifacts.

JAO's [AHC go-live notice](https://www.jao.eu/news/successful-go-live-core-advanced-hybrid-coupling)
dates Advanced Hybrid Coupling to delivery June 11 and lists RAM-at-clearing and
exchange-publication issues. It does not establish the cause of either observed
gap. Recovery from another authoritative publication or an explicit incomplete-data
product contract remains necessary before publishing these dates.

**Disposition, 2026-11-09:** accept June 2–9 and June 11 as nine unavailable days
in the historical product. Do not synthesize alpha, waive receipt evidence or keep
investigating/retrying these known gaps. Preserve the observations above; missing
manifests keep these days unavailable. Completion means publishing and verifying
the other 352 days in the 361-day range; these nine gaps do not block extending
the supported history. Unexpected failures remain retryable work.
