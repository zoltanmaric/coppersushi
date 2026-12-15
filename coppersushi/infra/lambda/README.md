# Static application hosting and publication

CloudFront serves app shells, shared assets and prepared CNEC/OPF files from
the private S3 bucket at [coppersushi.121gigawatts.org](https://coppersushi.121gigawatts.org).
The [Forecast Observatory publisher](../../../forecasts/web/README.md#public-observatory) owns the historical edition served at `/forecasts/`.
The native CNEC publisher Lambda and its Step Functions schedule prepare market data.
Python prepares sanctioned OPF hours offline; no public app server is required.

## Static product pages

Publish finished public files under the website bucket’s `site/` prefix. For
example, upload `index.html` to `site/notes/method/index.html` and its script
to `site/notes/method/plot.js`. CloudFront serves the page at `/notes/method/`
and its script at `/notes/method/plot.js`. A slashless extensionless URL
also serves the index. Use root-relative dependency URLs if readers can open
both URL forms. Paths use letters, digits, hyphens, underscores and interior
dots. Only put reader-facing output under `site/`. Keep working files elsewhere.

Upload dependencies before the index. Preserve content type and cache headers.
After updating a page, invalidate its public URL when needed and confirm the page
and its dependencies load. A private S3 origin can answer 403 for a missing object.
Published map URLs use the legacy lookup. Prepared data has separate cache
behaviors. Reserve `/data` and `/site` from static page publication.

## Deployment state

Tracked `coppersushi/infra/lambda/` owns Terraform source. Ignored `.secrets/aws-production/`
holds the authoritative `terraform.tfstate` and `terraform.tfvars.json`; read its
`README.local.txt` first. If missing, locate the primary checkout with
`git worktree list`. Never initialize replacement state. Refresh all tracked `*.tf`
and `.terraform.lock.hcl` in that directory; delete obsolete mirrored Terraform source
files while preserving state, inputs and rollback notes.

## Frontend and OPF publication

Use one merged checkout for preparation, publication and rollback notes:

1. Run `pixi run --locked setup-app`, `pixi run --locked frontend-test` and routing tests.
2. Generate token-free OPF files with
   `pixi run --locked -e build python -m coppersushi.pipelines.powerflow.data_sources.dataset coppersushi/networks/opf-2024-08-29.nc coppersushi/data/browser/data/opf/v2/opf-2024`.
3. Before overwriting UI or the OPF manifest, archive `data/cnec/v1/ui/` and
   `data/opf/v2/opf-2024/manifest.json` when present under a unique `ui-rollback/<release>/`
   prefix. If the active frontend still uses v1, archive its v1 manifest as well.
   Preserve the manifest matching the frontend release being saved.
   Use `aws s3 cp --copy-props default` to preserve encoding, MIME types
   and cache headers. Record the release revision and previous publisher digest
   in ignored deployment notes. Keep private rollback prefixes out of origin policy.
4. Publish immutable hours first:
   `pixi run --locked -e build python -m coppersushi.pipelines.powerflow.data_sources.dataset coppersushi/networks/opf-2024-08-29.nc coppersushi/data/browser/data/opf/v2/opf-2024 --bucket <bucket>`.
   This uploads all content-versioned hours before the timestamp manifest.
5. Publish view shells and shared assets:
   `pixi run --locked python -m coppersushi.frontend.packaging.publish --bucket <bucket>`.
6. Invalidate `/`, `/cnec*`, `/embed/cnec*`, `/opf-2024*`, `/embed/opf-2024*`,
   `/assets/*`, `/data/cnec/v1/ui/*` and `/data/opf/v2/opf-2024/manifest.json`.
   Quote paths. Wait for invalidation completion before verifying.
7. Through the public hostname, verify CNEC day/interval/reference/selection and
   Power Flow hours, hover content, direction markers, camera persistence, rapid
   scrubbing, embed sizing and loading/errors. Inspect console and failed requests.

Ordinary frontend updates require no image build or Terraform apply. Preserve immutable
OPF generations so cached manifests and rollback shells continue to resolve.

## Rollback

Restore the archived UI and matching OPF manifest with S3-to-S3
`cp --copy-props default`, then invalidate and verify again. Avoid timestamp-based
`sync`, which can skip same-size older assets. The immutable hours stay available.

For a publisher rollback, restore its previous digest as `producer_image_uri`
using the [publisher deployment steps](#publisher-deployment). If a data contract changed, also
[restore the matching CNEC manifests](#rebuilding-prepared-data-after-a-contract-change).

## Publisher deployment

For changes to market preparation, run `pixi run --locked setup-app`, build
`docker build -f coppersushi/infra/lambda/Dockerfile --platform linux/amd64 --provenance=false --target publisher -t <image> .`,
authenticate Docker to ECR with the configured AWS profile, and push a fresh immutable
tag to the `repository_url` output. Set `producer_image_uri` to its digest URI,
review a full saved Terraform plan, and apply it. Verify the publisher update,
workflow target and enabled daily schedule. Preserve its previous digest for rollback.

Set API key values separately with `python coppersushi/infra/lambda/configure-keys.py --profile <profile>`.
Keys come from the environment or ignored files; never put values in Terraform inputs,
command arguments or Git. The native publisher runs on `awslambdaric` and needs no Flask,
Dash or Web Adapter. For local map inspection, follow [Preview a candidate network](../../pipelines/powerflow/README.md#preview-a-candidate-network).

## GHCR authentication

A saved GHCR credential rejected with HTTP 403 can block pulling the public Pixi
image even when anonymous access and CI work. On macOS, an empty `DOCKER_CONFIG`
directory is not an anonymous test: Docker can still discover the native keychain
([Docker credential-store behavior](https://docs.docker.com/reference/cli/docker/login/#default-behavior)).

For a local Docker Desktop build without changing saved logins, explicitly supply
an empty GHCR auth entry and retain the current daemon endpoint:

```sh
(
  set -e
  registry_config=$(mktemp -d)
  trap 'rm -rf "$registry_config"' EXIT
  printf '%s\n' '{"auths":{"ghcr.io":{}}}' > "$registry_config/config.json"
  docker_endpoint=$(docker context inspect --format '{{.Endpoints.docker.Host}}')
  DOCKER_CONFIG="$registry_config" DOCKER_HOST="$docker_endpoint" \
    docker build -f coppersushi/infra/lambda/Dockerfile --platform linux/amd64 --provenance=false --target publisher -t <image> .
)
```

Use the normal Docker configuration for the ECR login and push. To repair the
normal GHCR login instead, refresh its credentials, or run `docker logout ghcr.io`
if authenticated GHCR access is no longer needed. A successful anonymous build
identifies the saved-credential problem; it does not establish why that credential
was rejected.

## Prepared CNEC data

Shared metadata and uniform interval objects live under `data/cnec/v3/` in the private cache bucket. The publisher writes immutable objects before replacing a manifest cached for 60 seconds. The browser loads the selected interval first and prefetches the rest in parallel through shared query keys. Dates without a prepared publication show an availability message.

Publish a day with `python -m coppersushi.pipelines.cnec.data_sources.bundles YYYY-MM-DD --bucket <cache_bucket>`.
Use `--refresh` to refresh upstream observations. To write local static files,
use `--directory coppersushi/data/browser` in place of `--bucket`. For an
archived day, set `--archive-bucket` or `COPPERSUSHI_CACHE_BUCKET`. The bundle
is written locally. When `COPPERSUSHI_CACHE_BUCKET` is set, preparation can also
write fetched JAO inputs to that bucket on a cache miss or refresh. For read-only
archive access, pass `--archive-bucket` and leave `COPPERSUSHI_CACHE_BUCKET` unset.
`pixi run --locked dev` reads published bundles. Frontend publication and rollback
follow [Frontend and OPF publication](#frontend-and-opf-publication).

### Rebuilding prepared data after a contract change

The scheduler skips any day whose manifest already exists. Deploying a publisher
image does not rebuild those days. For a data-contract change:

1. Save each existing supported day's manifest with the image/UI rollback notes.
   For the v2 → v3 migration, list `data/cnec/v2/` in the private bucket and select the dated manifests in the
   supported window (starting 5 November 2025). Preserve those v2 objects; publish
   and verify corresponding v3 manifests before frontend rollout. Use a fresh backfill
   report for the migration; resumed reports also recheck destination manifests.
2. From the new checkout, run the publication CLI above for **every listed day**.
   Do not use the scheduled handler: its manifest-existence check skips the work.
   The CLI prepares and publishes unconditionally; `--refresh` is only needed to
   refresh upstream observations. For historical days with accepted Polish
   attribution gaps, add `--allow-partial-attribution`; alpha and receipt checks
   still apply. Confirm every physical row has its required EIC.
3. Each rebuild writes a new immutable content-hash generation, then replaces the
   day manifest. Invalidate `/data/cnec/v3/*/manifest.json` on CloudFront and wait
   for completion before publishing the new frontend. Keep the previous generations.
4. Deploy the matching publisher and frontend following the deployment steps above.
   Existing open tabs may fail validation during this silent-release cutover; reload
   them after the new frontend is published. No cross-version compatibility is promised.

For pre-archive delivery days, use `--legacy-prices` to rebuild from a retained
price CSV in `electricity-maps/` under the local data directory, or from its private
S3 cache entry in `COPPERSUSHI_CACHE_BUCKET` when the local file is absent.
Both the single-day publisher and historical backfill require a validated price
table for each requested delivery day. A missing or invalid table blocks that
day. Restore the original retained input before retrying.
With `--legacy-prices --refresh`, the single-day publisher still uses retained
prices and refreshes the other inputs.

To audit a pre-archive range, run
`python -m coppersushi.pipelines.cnec.data_sources.backfill <start> <end> --report <report.jsonl> --legacy-prices`.
Add `--bucket <publish_bucket>` to publish eligible days with no manifest.
The report records each day's outcome and rechecks older rows that lack the
retained-price audit.

Restore a backed-up v3 day manifest with <code>python -m coppersushi.pipelines.cnec.data_sources.publication_evidence restore DAY --bucket BUCKET --from-key PRIVATE_BACKUP_KEY</code> to preserve the first publication receipt and detect competing writes.

Rollback restores the saved manifests **as well as** the previous image and UI,
then invalidates manifests and frontend assets. Old generations alone are insufficient:
the restored manifest must point to the generation matching that reader's contract.

### Daily publication

EventBridge Scheduler starts a Step Functions Standard execution at 15:50 Europe/Brussels. The scheduled instant pins tomorrow’s delivery date, including across DST. A dedicated publisher first requires JAO monitoring to mark Active FB Constraints, Allocation Constraints, Alpha factor from MCP and Net Position as Received for that delivery day. Only then are sparse active rows meaningful: a received empty set is valid; an absent or pending publication is retried. Interval attribution and prices must also be complete before fetching geometry. If only the Polish alternative-price feed is empty, the publisher serves available data with an interval warning wherever the cap contribution is unknown. The manifest’s S3 metadata records partial attribution.

Each execution starts its 24-hour clock when it first sees a partial day, even if an earlier run published that day. It waits 15 minutes between attempts during those 24 hours, then one hour. [Executions already running at deployment keep their previous schedule](https://docs.aws.amazon.com/step-functions/latest/apireference/API_UpdateStateMachine.html).

Complete days are skipped. A persistent gap can exhaust the [Step Functions execution history limit](https://docs.aws.amazon.com/step-functions/latest/dg/service-quotas.html) of 25,000 events in about 112 days, sooner if earlier attempts used extra events.

Before the first publication, missing inputs and transient upstream failures trigger a retry after two minutes. Initial attempts stop at the configured 20:50 Europe/Brussels deadline on the scheduled local date. An attempt already in flight can finish later. Unexpected failures get three short retries, then fail visibly in the execution history. Lambda only runs during an attempt. Every deferred attempt logs its delivery date, exception type and reason to the publisher’s CloudWatch log. Unpublished days in the browser recheck the manifest every minute while visible and on return to the page; polling stops once any manifest loads. To see a correction in a tab that loaded a partial day, reload after the manifest’s 60-second cache expires.

JAO’s [Core handbook](https://publicationtool.jao.eu/PublicationHandbook/Core_PublicationTool_Handbook_v2.2.pdf) lists active constraints at 13:30 D−1 and alpha/net positions at 15:50 D−1. All required feeds must be complete before the manifest is exposed.

The reserve-enriched Critical Elements publication uses `data/cnec/v3`.
Populate required historical days through the existing publisher/backfill path before
switching the frontend to v3. Preserve v2 objects for older clients. Refresh a v3 day
explicitly to retry missing PSE evidence; completed publications are otherwise skipped.

## Fixed export-cap study

The third page and two embeds use the existing static origin. Prepare the complete
fixed-window artifact from the investigated CSV and prepared November extension:

```sh
pixi run --locked python -m scripts.polish_cap_page build --baseline <baseline.csv> --extension <prepared-extension-directory> --directory coppersushi/data/browser
pixi run --locked python -m scripts.polish_cap_page publish --directory coppersushi/data/browser --bucket <bucket>
```

The build reconciles all binding rows against immutable CNEC generations, verifies
the overlap and complete population, and writes under
`data/cnec/studies/polish-export-caps/`. The local preview serves this study from disk.
Publication validates the content hash and checks that pinned map metadata exists
in S3 before uploading the study, then its manifest. Preserve all pinned generations.
Raw research files remain local; review redistribution rights before publication.

Archive the study manifest alongside the UI before replacing either. Publish the
study before the frontend shells. The initial route addition needs a reviewed full
Terraform plan from the existing state; later content updates do not. Invalidate
`/polish-export-caps*`, `/embed/polish-export-caps/*`, the study manifest and the
frontend paths listed above. Wait for completion, then verify all three public
routes, the fixed counts, filters, independent row scrolling, cross-day selection
and camera reload. Rollback restores the archived study manifest and UI together.

## Market archive collection

Build and push the Lambda Dockerfile’s `market-collector` target. Set `market_collector_image_uri`
to the immutable digest and configure the Electricity Maps and ENTSO-E credentials
with `configure-keys.py --profile "$AWS_PROFILE" --market-archive`.

Each enabled publisher gets one EventBridge Scheduler target. It runs at minutes
10, 25, 40 and 55 of each Berlin hour. The [polling policy](../../pipelines/market_data/polling.py)
uses the scheduled timestamp even on delayed deliveries. Start the new auction at
12:55, the [earliest preliminary SDAC release](../../../coppersushi-wiki/flow-based-market-coupling.md#day-ahead-timeline-core-cet).
This is a first check for the coupled feeds, with no promise that an individual
publisher will be ready then. Each tick retries incomplete work subject to cooldowns.
For prices and spreads, refresh completed scopes at minutes 10 and 40 from 13:00
through 18:59 and every tick in the 09:00 and 10:00 hours on delivery day.
EPEX refreshes all three listed dates daily.

Keep `enable_epex_curves=false` until the incident handler can read curve editions
and a full pass fits the 2,048 MB and 900 second Lambda limits. Update the monitoring
topic policy before enabling the EPEX destination alarm. Review the saved plan for
one schedule per publisher and the incident route. The offline checks in
[tests](tests/market_archive.tftest.hcl) run with Terraform 1.17.2 using
`terraform -chdir=coppersushi/infra/lambda test` after a backend-free initialization
in the tracked source directory.

Set `market_collector_alert_topic_arn` to a standard SNS topic in the collector region with a confirmed operator subscription. To use the [monitoring topic](../../../monitoring/infra/main.tf), apply its topic policy before enabling the schedules. For another topic, authorize `cloudwatch.amazonaws.com` from your account and the exact alarm ARNs listed below, including `coppersushi-market-schedule-dropped`.

| Operator notification | What to check |
| --- | --- |
| CloudWatch alarm `coppersushi-market-schedule-dropped` | Scheduler exhausted its delivery retries before Lambda accepted an event. Inspect the `coppersushi-market-archive` schedule group and target permissions. Its [dropped invocation count](https://docs.aws.amazon.com/scheduler/latest/UserGuide/monitoring-cloudwatch.html) covers every enabled publisher. The alarm sends one notification on entry to ALARM. Further drops count toward the metric while the alarm stays active. |
| Lambda asynchronous failure record | Lambda accepted the event and exhausted its execution retries. Find the function ARN and request ID in the record. Trace `poll_started`, `raw_saved` and the failed operation by attempt ID in CloudWatch Logs. |

Each fresh poll gets a new attempt ID. During a cooldown the collector makes no publisher request. A Lambda retry uses its [original request ID](https://repost.aws/knowledge-center/lambda-function-async-delays) to find earlier failures from the same invocation. If one zone returned malformed data before another triggered the cooldown, the retry reports the malformed zone and its attempt ID. If a retry finds its own cooldown receipt without a completed diagnostic, it reports the unfinished archive write and the original attempt ID. Use that ID to find the failed operation in the initial invocation logs. A fully recorded throttle or an unrelated invocation defers quietly. A raw receipt alone means “response received; processing outcome unknown.” An `edition_published` event with zero rows identifies a validated empty response.

### Collector incident emails

With `route_market_incidents` enabled, all publishers share one incident workflow. It sends an **ALARM** email on the first actionable exhausted poll for each publisher, delivery date and zone. Repeat failures stay under the open alert. **RECOVERED** means a later edition from that publisher reached S3 with the complete expected interval grid for the same scope. JAO uses the Core spread interval grid. Individual borders are still checked by price resolution. EPEX requires both curve sides in each interval. Empty and partial editions, quiet periods, cooldowns and other publishers' editions leave the alert open. The existing verified read-timeout filters still apply when configured.

The incident Lambda reads Lambda destination and S3 edition events from EventBridge. DynamoDB updates the state and queues each new email in one transaction. The sender records SNS acceptance before delivering subsequent transitions for that scope. A late edition can close the active incident and leave a newer failure open. The workflow retains the current state and the emails it issued. It does not reconstruct historical email pairs after newer evidence has superseded them. Standard SNS delivery can repeat if acceptance is ambiguous. Use the transition ID in the email to identify a repeat.

#### Stage and switch the route

1. From merged `main`, build the `market-collector` target and publish its immutable digest. Apply the monitoring topic policy for the new health alarms before staging. Set `market_incident_image_uri` and update `market_collector_image_uri` to that digest. Keep `route_market_incidents=false` for the first full saved plan and apply. Review the plan for archive, schedules and the existing alert subscription.
2. Select a historical delivery date with a complete archived edition and a failure before it. Invoke `coppersushi-trial-market-incidents` synchronously with a native Lambda failure envelope, then with the S3 Object Created envelope for the archived edition. Add `"notification_test": true` at the top level of both envelopes. Use the private event and receipt details from that archive. The test scope is isolated from live incidents and both subjects start with `TEST`. Check the handler's transition logs, the sender's SNS acceptance logs and the two received emails. A repeated test of the same publisher, day and zone must use a later failure and complete edition, or use a different scope.
3. Set `route_market_incidents=true` and review the full plan. Terraform checks the [EventBridge rule quota](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-quota.html) separately from pattern matching. Apply the plan, then check the collector destinations, EventBridge rule targets, stream event source mapping and existing transport alarms. Check the first actionable failure and matching recovery in the logs and inbox. To revert routing, set `route_market_incidents=false` and review and apply a full plan. Keep the incident image and table to preserve pending transitions and evidence.

#### Recover a notification delivery

Check the `coppersushi-market-incidents-dead-letter` queue when its alarm fires. For a failed EventBridge delivery, retry its original envelope with the incident handler. For an exhausted async incident-handler event, use its `requestPayload`. Check the table item for the scope before replay; older and repeated evidence is ignored.

For a sender failure, find the pending transition using the sender log's scope and transition ID. If the sender did not run or its log expired, list pending table items. A stream dead-letter message itself carries stream coordinates.

```sh
aws dynamodb scan --table-name coppersushi-market-incidents \
  --filter-expression 'attribute_exists(transition_id) AND attribute_type(sent_at, :pending)' \
  --expression-attribute-values '{":pending":{"S":"NULL"}}' \
  --projection-expression '#scope, #record, previous' \
  --expression-attribute-names '{"#scope":"scope","#record":"record"}'
```

Invoke `coppersushi-trial-market-incidents-notify` synchronously with `{"scope":"publisher/YYYY-MM-DD/zone","record":"<transition ID>"}`. The sender publishes pending predecessors first. A pending sender claim expires after one minute. If a send is already claimed, wait for the sender to finish or for the claim to expire before retrying. Confirm the sender log and each table row's `sent_at` and `sns_message_id` before clearing the queue message. These mark acceptance by SNS. Check the subscription separately when SNS accepted a message and it did not arrive in the inbox.

### Inspect and verify collection

To witness a completed delivery day on demand, invoke a price or spread publisher’s Lambda:
`aws lambda invoke --function-name coppersushi-trial-market-entsoe --cli-binary-format raw-in-base64-out --payload '{"publisher":"entsoe","delivery_day":"2026-11-20"}' /tmp/market-poll-result.json`.
Repeat with `electricity_maps`, `smard`, or `jao` in both the function name and payload.
Inspect FunctionError and the returned attempt IDs. Inspect private archive objects
for diagnostics; an empty feed and an HTTP failure have distinct outcomes.

Before switching a consumer to the production archive, record both checks in the rollout notes:

1. Use the first deployed poll that publishes an edition. With the consumer’s production role, call [`read_editions`](../../pipelines/market_data/data_sources/editions.py) for prices and spreads with an aware cutoff after the publication second. For EPEX call `read_edition` with the capture key and ETag from its S3 creation event and verify the referenced points. Use `edition_attempt_id` from the `edition_published` log entry. When two passes overlap, the selected receipt can differ from the current request’s `attempt_id`. Use [`read_response`](../../pipelines/market_data/data_sources/responses.py) with the edition’s attempt ID and check that the receipt matches the edition and identifies the expected publisher, zone and delivery day. Record the role, day, cutoff, edition key and attempt ID. Keep response bytes private.
2. When the delivery alarm is OK, send a labeled test through its real action with `aws cloudwatch set-alarm-state --alarm-name coppersushi-market-schedule-dropped --state-value ALARM --state-reason "Rollout test of market schedule delivery alert"` in the collector region. Check the alarm history for successful SNS delivery. Ask the intended operator to confirm the alarm name, test reason and receipt time. This tests the topic policy and subscription. The first scheduled poll separately verifies Scheduler can deliver to Lambda.

Collect the required delivery days before cutting consumers over. An on-demand
historical poll establishes usability from its actual collection and validation onward.
For a pre-archive decision deadline use the registered historical replay contract.
Keep `market-data/` private; only the product's existing public CNEC output is served.

### Critical Elements deadline alarms

Set `critical_elements_first_delivery_day` once to the first delivery date covered by this rollout.
Use the updated publisher image and grant the two alarms SNS publishing rights before enabling the check.
Every five minutes, including the configured local deadline minute, the independent checker compares
first-publication receipts with the deadline. The private S3 checkpoint at
`market-data/decisions/cnec/deadline/checkpoint.json` lists overdue delivery dates in `missing`.
For each date, inspect the sibling dated directory for the original deadline, observation time and recovery.
Read the producer log for that date and any `incomplete-*.json` price-decision keys it identifies.

`coppersushi-critical-elements-overdue` sends one notification while maps remain missing. An already recovered
late map leaves dated evidence. `coppersushi-critical-elements-check-missing` monitors the successful
check sample count. If it fires, inspect the checker schedule and its Lambda logs. Restore the checker
and invoke it with an aware `scheduled_at` timestamp to catch up from its checkpoint.
A conditional S3 lease serializes overlapping checks through metric delivery. A crashed check’s lease expires
one minute after its Lambda timeout. The next check then resumes from the saved checkpoint.

### Collector timeout notifications

ENTSO-E and JAO share the EventBridge failure rule. Each Lambda still retries twice.
The rule suppresses an exhausted invocation only when the collector confirms upstream timeouts
across the entire retry budget. Eligible failures are upstream read timeouts and ENTSO-E HTTP 599
responses whose archived error map contains only `uu-gateway-router/connectTimeout`. Other HTTP errors,
archive failures and missing evidence still notify the operator. When a poll fails, its alert includes
earlier diagnosed poll failures from the same invocation, including zones that subsequently recovered.

For a new publisher cutover, deploy its collector image and rule before enabling its routing flag.
Grant the topic's resource policy permission for the CloudWatch alarms
`coppersushi-market-entsoe-destination-failed`, `coppersushi-market-jao-destination-failed` and
`coppersushi-market-entsoe-alert-delivery-failed`, in addition to the product and scheduler alarms.
The first two cover Lambda destination delivery. The third covers the shared rule's target.

Verify a successful checker sample and evidence of product alarm entry, automatic recovery and a
missing-check notification. Reuse verified rollout evidence while those alarm actions are unchanged.
Use EventBridge's TestEventPattern on the deployed
`coppersushi-entsoe-actionable-failure` rule. Exhausted `PublisherReadTimeoutOnly` and legacy
`EntsoeReadTimeoutOnly` records stay quiet. Mixed, aged-out and unknown records match.
While `route_market_incidents=false`, send a labelled actionable record and a timeout-only control on
`coppersushi-entsoe-failures` before switching a publisher to the legacy filtered route. Verify one rule invocation and one delivered SNS notification. Enable `route_jao_failures=true` or `route_entsoe_failures=true` for the verified
publisher and apply a reviewed full plan. Confirm the Lambda destination and retry count.
Set that publisher's flag to false to disable its filter. The stateful incident route, when enabled, still handles that publisher's exhausted events.
