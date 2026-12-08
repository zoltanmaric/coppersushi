"""Scheduled timestamps select delivery dates in market time, including DST."""
from pytest import MonkeyPatch
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from coppersushi.pipelines.cnec.job import PublicationDeadline, PublicationJob


@pytest.mark.parametrize(('instant', 'delivery'), [
    ('2026-11-06T12:00:00Z', date(2026, 11, 7)),
    ('2026-07-06T11:00:00Z', date(2026, 7, 7)),
    ('2026-03-28T23:30:00Z', date(2026, 3, 30)),
    ('2026-10-24T22:30:00Z', date(2026, 10, 26)),
])
def test_scheduled_instant_pins_next_market_day(instant: str, delivery: date) -> None:
    assert PublicationJob.model_validate({'started_at': instant}).day.date == delivery


def test_schedule_requires_an_aware_instant() -> None:
    with pytest.raises(ValidationError):
        PublicationJob.model_validate({'started_at': '2026-11-06T13:00:00'})


def test_partial_publication_waits_then_replaces_the_same_manifest(monkeypatch: MonkeyPatch) -> None:
    from types import SimpleNamespace
    from coppersushi.pipelines.cnec.data_sources import scheduled
    from coppersushi.pipelines.cnec.readiness import PublicationNotReady

    job = PublicationJob.model_validate({'started_at': '2026-11-19T14:50:00Z'})
    deadline = PublicationDeadline(hour=20, minute=50, timezone=ZoneInfo('Europe/Brussels'))
    clock = lambda: job.started_at
    state: tuple[str, str | None] = ('missing', None)
    source_ready = False
    writes = []
    monkeypatch.setattr(scheduled.bundles, 'publication_state', lambda *args: state)

    def prepare(day: Any, *, refresh: bool, allow_partial_attribution: bool, require_valid_rows: bool, archive_bucket: str) -> SimpleNamespace:
        assert refresh and require_valid_rows and archive_bucket == 'test'
        if not source_ready and not allow_partial_attribution:
            raise PublicationNotReady('still waiting')
        return SimpleNamespace(awaiting_polish_price=not source_ready)

    monkeypatch.setattr(scheduled.bundles, 'prepare', prepare)
    monkeypatch.setattr(scheduled.bundles, 'publish', lambda *args, **kw: writes.append(kw['manifest_options']))
    assert scheduled.attempt(job, 'test', deadline, clock=clock).awaiting_attribution
    clock = lambda: job.started_at + timedelta(days=1)
    state = ('partial', 'previous-etag')
    assert scheduled.attempt(job, 'test', deadline, clock=clock).awaiting_attribution
    source_ready = True
    result = scheduled.attempt(job, 'test', deadline, clock=clock)
    assert result.ready and not result.awaiting_attribution
    assert writes == [{'IfNoneMatch': '*'}, {'IfMatch': 'previous-etag'}]

@pytest.mark.parametrize(('instant', 'utc_hour'), [
    ('2026-03-29T13:50:00Z', 18),
    ('2026-10-25T14:50:00Z', 19),
])
@pytest.mark.parametrize('minute', [50, 42])
def test_initial_attempt_expired_at_configured_local_minute(monkeypatch: MonkeyPatch, instant: str, utc_hour: int, minute: int) -> None:
    from coppersushi.pipelines.cnec import handler as publisher
    from coppersushi.pipelines.cnec.data_sources import scheduled

    config = PublicationDeadline(hour=20, minute=minute, timezone=ZoneInfo('Europe/Brussels'))
    monkeypatch.setenv('CRITICAL_ELEMENTS_DEADLINE', config.model_dump_json())
    monkeypatch.setenv('COPPERSUSHI_CACHE_BUCKET', 'test')
    scheduled_day = date.fromisoformat(instant[:10])
    clock = datetime.combine(scheduled_day, datetime.min.time(), tzinfo=UTC).replace(hour=utc_hour, minute=minute)
    monkeypatch.setattr(publisher, 'attempt', lambda job, bucket, deadline:
                        scheduled.attempt(job, bucket, deadline, clock=lambda: clock))
    monkeypatch.setattr(scheduled.bundles, 'publication_state', lambda *args: ('missing', None))
    monkeypatch.setattr(scheduled.bundles, 'prepare', lambda *args, **kwargs: pytest.fail('upstream request'))
    assert publisher.handler({'started_at': instant}, None)['expired']
    clock += timedelta(days=1)
    assert publisher.handler({'started_at': instant}, None)['expired']
