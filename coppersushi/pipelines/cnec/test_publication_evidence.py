from typing import Any
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
import json
from unittest.mock import Mock

from botocore.exceptions import ClientError
import pytest

from coppersushi.pipelines.cnec.data_sources import publication_evidence as evidence
from coppersushi.pipelines.cnec.models import DayManifest


def test_replacement_and_recovery_keep_the_first_readable_origin_time() -> None:
    day = date(2026, 12, 2)
    last_modified = datetime(2026, 12, 1, 19, 49, 59, tzinfo=UTC)
    original = DayManifest(day=day, generation='a' * 24)
    corrected = DayManifest(day=day, generation='b' * 24)
    client = Mock()
    missing = ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')

    def response(manifest: DayManifest) -> dict[str, Any]:
        return {'Body': BytesIO(manifest.model_dump_json().encode()), 'ETag': manifest.generation,
                'LastModified': last_modified}

    client.get_object.side_effect = [response(original), missing]
    client.put_object.side_effect = TimeoutError('receipt interrupted')
    with pytest.raises(TimeoutError, match='receipt interrupted'):
        evidence.replacement_condition(client, 'origin', day)
    client.get_object.side_effect = [response(original), missing]
    client.put_object.side_effect = None
    assert evidence.replacement_condition(client, 'origin', day) == {'IfMatch': original.generation}
    receipt = client.put_object.call_args.kwargs
    assert receipt['IfNoneMatch'] == '*'
    last_modified += timedelta(hours=6)
    client.get_object.side_effect = [response(corrected), {'Body': BytesIO(receipt['Body'])}]
    observed = evidence.first_publication(client, 'origin', day)
    assert observed is not None
    assert observed.generation == original.generation
    assert observed.available_at == datetime(2026, 12, 1, 19, 50, tzinfo=UTC)
    client.get_object.side_effect = missing
    assert evidence.first_publication(client, 'origin', day) is None


def test_restore_rejects_another_delivery_day_before_touching_origin() -> None:
    day = date(2026, 12, 2)
    other = DayManifest(day=day + timedelta(days=1), generation='a' * 24)
    client = Mock()
    client.get_object.return_value = {'Body': BytesIO(other.model_dump_json().encode())}
    with pytest.raises(ValueError, match='Expected a manifest'):
        evidence.restore_manifest(client, 'origin', day, 'backup')
    client.put_object.assert_not_called()


@pytest.mark.parametrize('bad_fields', [
    {'day': 1796169600}, {'day': '1796169600'}, {'day': '20261202'}, {'unrecognized': True},
])
def test_browser_invalid_manifest_cannot_establish_publication(bad_fields: dict[str, Any]) -> None:
    from pydantic import ValidationError

    day = date(2026, 12, 2)
    raw = {'day': day.isoformat(), 'generation': 'a' * 24, **bad_fields}
    client = Mock()
    client.get_object.return_value = {'Body': BytesIO(json.dumps(raw).encode())}
    with pytest.raises(ValidationError):
        evidence.first_publication(client, 'origin', day)
    client.put_object.assert_not_called()
