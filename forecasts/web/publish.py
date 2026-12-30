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


def stage(run: Path, site: Path) -> Path:
    """Prepare a complete release before switching the public entry page."""
    page = site / "forecasts"
    release = f"releases/{uuid4().hex}/"
    directory = page / release
    directory.parent.mkdir(parents=True, exist_ok=True)
    index = build_site(run, directory)

    # Keep fragment navigation at /forecasts/ and assets in the same release.
    entry = re.sub(r'(?:src|href)="([a-zA-Z0-9_.-][^"#:?]*)(?:[?#][^"]*)?"',
                   lambda match: match.group().replace('="', f'="{release}', 1),
                   index.read_text())
    temporary = directory / ".entry"
    temporary.write_text(entry)
    return temporary.replace(page / "index.html")


def publish(run: Path, bucket: str) -> None:
    """Upload dependencies before the entry page so previous releases stay readable."""
    with TemporaryDirectory() as temporary:
        site = Path(temporary) / "site"
        entry = stage(run, site)
        client = boto3.client("s3")
        files = sorted(path for path in site.rglob("*") if path.is_file() and path != entry)
        for path in [*files, entry]:
            client.put_object(
                Bucket=bucket, Key=path.relative_to(temporary).as_posix(),
                Body=gzip.compress(path.read_bytes(), mtime=0),
                ContentType=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                ContentEncoding="gzip", CacheControl="public,max-age=0,must-revalidate",
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--bucket", required=True)
    args = parser.parse_args()
    publish(args.run, args.bucket)
