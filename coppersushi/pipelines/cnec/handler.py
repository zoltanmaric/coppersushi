"""Native Lambda boundary for one scheduled publication attempt."""
import os
from typing import Any
from coppersushi.pipelines.cnec.job import PublicationDeadline, PublicationJob
from coppersushi.pipelines.cnec.data_sources.scheduled import attempt


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    job = PublicationJob.model_validate(event)
    deadline = PublicationDeadline.model_validate_json(os.environ['CRITICAL_ELEMENTS_DEADLINE'])
    return attempt(job, os.environ['COPPERSUSHI_CACHE_BUCKET'], deadline).model_dump(mode='json')
