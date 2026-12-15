# Market data

[Data pipelines](../README.md)

An **edition** is the validated price, border-spread or curve capture table from one publisher response. For a delivery day and cutoff, the archive returns every eligible edition, including zero-row tables and earlier versions later corrected.

Suppose a response arrives at 10:58 and its edition reaches S3 at 11:04. An 11:00 replay returns nothing. An 11:05 replay returns that edition. If a correction reaches S3 at noon, a 12:01 replay returns both.

```mermaid
flowchart TB
    Publishers["Market publishers<br/>including EPEX SPOT"]
    Scheduler["EventBridge Scheduler"] -->|Publisher and scheduled time| Runtime["Collector · AWS Lambda"]
    Runtime -->|Read EPEX dates and zones| Publishers
    Runtime -->|Pin window and checkpoint completed scopes| Archive
    Archive -->|Window and completed scopes| Runtime
    Runtime -->|Due delivery days and zones| Caller
    Scheduler -->|Dropped invocations| Alarm["Delivery alarm · CloudWatch"]
    Alarm -->|Delivery failure alarm| Alerts["Operator alerts · SNS"]
    Runtime -->|Exhausted invocations| Route["EventBridge"]
    Archive -->|Edition creation| Route
    Route -->|Actionable failures and edition events| Incidents["Incident handler · Lambda"]
    Archive -->|Archived diagnostics and validated editions| Incidents
    Incidents -->|Incident state and pending email| State[("Incident table · DynamoDB")]
    State -->|Pending email| Notify["Email sender · Lambda"]
    Notify -->|Alarm and recovery| Alerts
    Consumer["Price consumer"]
    subgraph Market["Market data · Python library"]
        Caller["Publisher collector"]
        Writer["Archive writer"]
        Resolver["Price resolver"]
    end
    Archive[("Private S3 archive")]
    Archive -->|Capture and ordered vertices by revision| Curves["Curve analysis"]
    Caller -->|Poll for delivery day| Publishers
    Publishers -->|HTTP response| Caller
    Caller -->|Publisher retry time| Archive
    Archive -->|Invocation history and raw gateway responses| Runtime
    Archive -->|Saved cooldown| Caller
    Caller -->|Response bytes, parsed rows or failure details| Writer
    Writer -->|Raw attempts, validated editions and diagnostics| Archive
    Consumer -->|Delivery day, zones, cutoff and source policy| Resolver
    Archive -->|Receipts, eligible editions and diagnostics| Resolver
    Resolver -->|Quarter-hour prices and evidence, or failure reasons| Consumer
    click Incidents "https://github.com/zoltanmaric/coppersushi/blob/main/coppersushi/infra/lambda/README.md#collector-incident-emails"
```

The [operator runbook](../../infra/lambda/README.md#collector-incident-emails) owns incident routing, recovery and email delivery. The diagram shows the incident route when enabled.

The [collector](data_sources/collect_market_editions.py) checks the publisher’s saved cooldown before each request. An active cooldown defers the poll.

SMARD may return an empty HTTP 404 for Monday’s new weekly file on Sunday. Before 14:00 market time the collector records that response as pending. From 14:00 it reports a missing file or missing delivery intervals as a failure. Valid prices remain available in the archive.

## Selecting work

[Scheduler](../../infra/lambda/README.md#market-archive-collection) supplies the instant for each
[collection pass](data_sources/scheduled_collection.py). A conditional S3 write under
`market-data/polls/` identifies duplicate deliveries. Each completed zone and day
gets a checkpoint for its [refresh period](polling.py). The writer pins a validated
receipt before publishing the edition. If the checkpoint write is interrupted, the
next attempt republishes from the same raw bytes. A retry skips completed scopes.
Prices and spreads reopen for correction checks. EPEX reopens every auction day.
An incomplete publication still missing at the first tick after 18:30 Berlin on
the auction day becomes a failure. The collector keeps checking through the delivery
day for prices and spreads and while the delivery date remains in the EPEX window
for curves. SMARD retains its earlier deadline below.

For EPEX the collector archives the date picker response, checks all 21 supported
zones and pins three consecutive dates only when the latest is tomorrow relative
to the auction day. While the previous window remains visible, retries include its
oldest outstanding scopes. On rollover, any unresolved scopes for the departing
date are recorded under its checkpoint prefix in `expired.json`. A curve requires
both sides of every quarter. Repeated autumn clock labels fail validation until
their ordering can be verified.

### First check by source

All five feeds depend on the same [12:55 preliminary SDAC result](../../../coppersushi-wiki/flow-based-market-coupling.md#day-ahead-timeline-core-cet).
Use that lower bound for the first check. A source may publish later.

| Feed | Timing evidence |
| --- | --- |
| ENTSO-E | [Exchanges or grid operators supply the auction result](../../../coppersushi-wiki/price-forecasting/data-sources.md). |
| Electricity Maps | [The actual-price feed](../../../coppersushi-wiki/electricity-maps-api.md) reports day-ahead prices. No earlier release has been established. |
| SMARD | [SMARD republishes ENTSO-E and allows until 14:00](../../../coppersushi-wiki/price-forecasting/data-sources.md). |
| JAO | [The Core handbook](../../../coppersushi-wiki/literature/jao-core-publication-handbook.md) lists 15:50 for spreads. Check from 12:55 to catch an early release. |
| EPEX | [Observed update times](../../../coppersushi-wiki/flow-based-market-coupling.md#day-ahead-timeline-core-cet) do not guarantee complete curves. |

## Write and read an edition

1. Save the response with [`save_response`](data_sources/responses.py). It returns the receipt once the raw bytes are durable. A transport error goes through `save_failure`.
2. Parse the bytes held by the caller. Pass the receipt and rows to [`publish_edition`](data_sources/editions.py). It validates [prices and spreads](edition_models.py) or [curve tables](epex_curves.py) and writes an immutable Parquet edition. A retry with identical evidence preserves the original publication time.

For curves the writer first stores the ordered vertices under `market-data/curve-points/v1/`
by revision hash. The capture edition links that revision to its raw receipt.
`read_edition` verifies the receipt, capture and point hash for a given edition key and ETag.
Use `read_editions(client, bucket, day, cutoff)` for prices and spreads. S3 reports publication to the second, so the reader excludes objects written during the cutoff second.

## Inspect an attempt

[`read_response`](data_sources/responses.py) returns the receipt and exact archived bytes, including an empty body or an HTTP error page. A transport failure raises `NoResponseBody` with the recorded reason. A parse failure leaves the raw bytes available for inspection.

[`read_day_diagnostics`](data_sources/responses.py) returns pending publications and failures recorded by cutoff. A raw receipt alone means the outcome is still unknown.

Each [publisher client](data_sources/collect_market_editions.py) handles one feed. An empty auction series records zero observations. A failed request retains its diagnostics. The collector stores a publisher’s retry time before reading the response body. If the body stalls, the failure receipt retains the HTTP status and safe headers. If a response echoes a credential, the collector redacts it and records a failure.

## Price selection

Pass a delivery day, zones, cutoff and source policy to [`resolve_day`](data_sources/prices.py). The [resolver](resolution.py) selects revisions per publisher and quarter. The reader checks the raw receipt’s publisher before opening a Parquet file for a policy. Full-day audits skip this receipt lookup and read every eligible edition. A row qualifies once its edition is available and its reported publisher update time, if present, has passed or equals the cutoff. A derived price becomes available with its last qualifying input. A correction to one quarter preserves earlier quotes for the others. Each selected price carries the policy ID, edition key and raw attempt ID for each contributing observation.

Critical Elements ⚡️ accepts Electricity Maps quotes. The free-source forecast excludes them, including as anchors for signed JAO border spreads. Disagreeing eligible direct quotes raise a conflict. If Electricity Maps and another eligible direct publisher agree for the same zone and quarter, the resolver accepts the direct price. If Electricity Maps is the only eligible direct publisher for that zone and quarter, the resolver checks its quote against prices implied by eligible anchors and spreads. A disagreement stops resolution with both evidence chains. A missing quarter carries the attempt IDs of eligible empty direct editions for its zone and its reachable anchors. Only when a quarter is missing does the resolver read the day’s failure diagnostics. It attaches direct-publisher failures in the requested zone or a zone reachable through eligible spreads that quarter. The day audit retains all failure diagnostics.

## Replay EPEX aggregated curves locally

From this directory, set `PYTHONPATH` to the repository root and use its default Pixi environment.
Set `EPEX_CURRENT` to the current coverage JSON (with the original attempts) and
`EPEX_PREVIOUS` to the previous manifest. Each response file is relative to its manifest.
Set `EPEX_REPLAY_OUTPUT` to a fresh private output directory per replay.

```sh
kedro run --pipeline replay_market_editions --params "output=$EPEX_REPLAY_OUTPUT"
kedro viz run --include-hooks --params "output=$EPEX_REPLAY_OUTPUT"
```

The local replay lists all five publishers in `publisher_products` and selects
the EPEX archive for this run. Expand `validate_publisher_attempts` to inspect
the original polls and retries. The local `market_editions` index checks the
stored point count for each selected response. No AWS resources are accessed.

Inspect `unresolved_gaps` for missing
market days even when the replay succeeds. `curve_captures` links the selected
response hash to a revision of the ordered coordinates for that market day.
Join `curve_points` by `revision_sha256` and order each side by `source_order`.
The silver snapshot includes all complete market days, including unchanged revisions.
