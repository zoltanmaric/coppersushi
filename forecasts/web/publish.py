"""Publish the Forecast Observatory under the site's unlisted /forecasts/ route."""
import argparse
import gzip
import mimetypes
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import boto3

from forecasts.web.explain import export
from forecasts.web.graphs import publish_current_graphs


def add_current_graphs(index: Path) -> None:
    """Add the current registry and expose its viewer in the hosted page."""
    publish_current_graphs(index.parent)
    html, count = re.subn(r'<template id="current-forecast-graphs">(.*?)</template>',
                          r'\1', index.read_text(), count=1, flags=re.DOTALL)
    if count != 1:
        raise ValueError("Expected the current graph template")
    index.write_text(html)


def build_site(run: Path, site: Path) -> Path:
    """Prepare the hosted page with live editions and lazy historical evidence."""
    index = export(run, site)
    add_current_graphs(index)
    html = index.read_text()
    history = '<script src="data.js" defer></script>'
    if html.count(history) != 1:
        raise ValueError("Expected one historical payload script in the Observatory template")
    index.write_text(html.replace(history, '<link id="historical-payload" href="data.js"><meta name="forecast-editions" content="/data/forecasts/editions/">'))
    return index


def publish(run: Path, bucket: str) -> None:
    """Build from a verified run and publish only files produced by this build."""
    with TemporaryDirectory() as temporary:
        site = Path(temporary) / "site"
        index = build_site(run, site)
        client = boto3.client("s3")
        release = f"releases/{uuid4().hex}/"

        def upload(key: str, body: bytes) -> None:
            client.put_object(
                Bucket=bucket, Key=f"site/forecasts/{key}",
                Body=gzip.compress(body, mtime=0),
                ContentType=mimetypes.guess_type(key)[0] or "application/octet-stream",
                ContentEncoding="gzip", CacheControl="public,max-age=0,must-revalidate",
            )

        for path in sorted(site.rglob("*")):
            if path.is_file():
                upload(release + path.relative_to(site).as_posix(), path.read_bytes())

        # Keep same-page fragment navigation at /forecasts/. Point relative file
        # references at the complete release, including the graph page.
        entry = re.sub(r'(?:src|href)="([a-zA-Z0-9_.-][^"#:?]*)(?:[?#][^"]*)?"',
                       lambda match: match.group().replace('="', f'="{release}', 1),
                       index.read_text())
        upload("index.html", entry.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--bucket", required=True)
    args = parser.parse_args()
    publish(args.run, args.bucket)
