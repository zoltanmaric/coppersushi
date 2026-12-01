"""One attempt to publish tomorrow's complete market day."""
from collections.abc import Callable
from datetime import UTC, datetime
import logging
from urllib.error import HTTPError, URLError


from coppersushi.pipelines.cnec.prices import IncompletePrices
from coppersushi.pipelines.cnec.data_sources.archive_prices import RegionalPricesUnavailable, retain_failed_decision
from coppersushi.pipelines.jao.data_sources import publication as jao
from coppersushi.pipelines.cnec.data_sources import bundles
from coppersushi.pipelines.cnec.readiness import PublicationNotReady
from coppersushi.pipelines.cnec.job import PublicationDeadline, PublicationJob
from coppersushi.pipelines.cnec.job import PublicationResult


logger = logging.getLogger(__name__)


def attempt(job: PublicationJob, bucket: str, deadline: PublicationDeadline, *,
            clock: Callable[[], datetime] = lambda: datetime.now(tz=UTC)) -> PublicationResult:
    day = job.day
    state, etag = bundles.publication_state(day, bucket)
    if state == "complete":
        return PublicationResult(ready=True, day=day.date.isoformat())
    try:
        # An earlier partial response must not freeze a still-arriving publication.
        initial = state == "missing"
        scheduled_date = job.started_at.astimezone(deadline.timezone).date()
        if initial and clock() >= deadline.on(scheduled_date):
            return PublicationResult(ready=False, day=day.date.isoformat(), expired=True)
        bundle = bundles.prepare(day, refresh=True, allow_partial_attribution=initial,
                                 require_valid_rows=True, archive_bucket=bucket)
        options = {"IfNoneMatch": "*"} if initial else {"IfMatch": etag}
        bundles.publish(bundle, bucket, allow_partial_attribution=initial, manifest_options=options)
        return PublicationResult(ready=True, day=day.date.isoformat(), awaiting_attribution=bundle.awaiting_polish_price)
    except HTTPError as error:
        if error.code != 429 and error.code < 500:
            raise
        logger.warning("Publication %s deferred: %s: %s", day.date, type(error).__name__, error)
        return PublicationResult(ready=False, day=day.date.isoformat(), awaiting_attribution=state == "partial")
    except RegionalPricesUnavailable as error:
        key = retain_failed_decision(bucket, error.decision)
        logger.warning("Publication %s deferred: %s. Decision evidence: %s", day.date, error, key)
        return PublicationResult(ready=False, day=day.date.isoformat(), awaiting_attribution=state == "partial")
    except (PublicationNotReady, jao.RateLimited, IncompletePrices, URLError, TimeoutError) as error:
        logger.warning("Publication %s deferred: %s: %s", day.date, type(error).__name__, error)
        return PublicationResult(ready=False, day=day.date.isoformat(), awaiting_attribution=state == "partial")
