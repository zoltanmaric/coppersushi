"""Publish the Forecast Observatory under the site's unlisted /forecasts/ route."""
import argparse
import gzip
import mimetypes
from pathlib import Path
from tempfile import TemporaryDirectory

import boto3

from forecasts.web.explain import export


def publish(run: Path, bucket: str) -> None:
    """Build from a verified run and publish only files produced by this build."""
    with TemporaryDirectory() as temporary:
        site = Path(temporary) / "site"
        index = export(run, site)
        client = boto3.client("s3")
        assets = sorted(path for path in site.rglob("*") if path.is_file() and path != index)
        for path in [*assets, index]:
            client.put_object(
                Bucket=bucket, Key=f"data/forecasts/site/{path.relative_to(site).as_posix()}",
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
