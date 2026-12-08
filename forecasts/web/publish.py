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


def publish(run: Path, bucket: str) -> None:
    """Build from a verified run and publish only files produced by this build."""
    with TemporaryDirectory() as temporary:
        site = Path(temporary) / "site"
        index = export(run, site)
        client = boto3.client("s3")
        release = f"releases/{uuid4().hex}/"

        def upload(key: str, body: bytes) -> None:
            client.put_object(
                Bucket=bucket, Key=f"data/forecasts/site/{key}",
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
