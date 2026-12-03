"""Publish the exact input versions for a deployed forecast configuration."""
import argparse
import hashlib
from pathlib import Path

import boto3

from forecasts.inputs.snapshot import read_local
from forecasts.operations.approval import MethodApproval
from forecasts.operations.artifacts import Artifacts, sha256
from forecasts.operations.settings import Settings

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--image-digest", required=True)
    parser.add_argument("--archive-bucket")
    parser.add_argument("--replay")
    parser.add_argument("--publication-time")
    parser.add_argument("--mlflow-app")
    parser.add_argument("--method-approval", type=Path)
    args = parser.parse_args()
    if args.mlflow_app and not args.replay and args.method_approval is None:
        parser.error("Live MLflow releases require an owner method approval")
    store = Artifacts(boto3.client("s3"), args.bucket, None)
    manifest, _ = read_local(args.snapshot)
    names = [entry["file"] for entry in manifest["files"].values()] + ["manifest.json"]
    files = {name: store.retain(f"snapshots/{manifest['snapshot_id']}/{name}", (args.snapshot / name).read_bytes())
             for name in names}
    config = args.config.read_bytes()
    cfg = store.retain(f"inputs/{hashlib.sha256(config).hexdigest()}/config.json", config)
    approval_pin = None
    if args.method_approval is not None:
        approval = MethodApproval.model_validate_json(args.method_approval.read_bytes())
        if approval.config_sha256 != cfg.sha256 or approval.image_digest != args.image_digest:
            parser.error("Method approval does not match the configuration and image")
        raw_approval = approval.model_dump_json().encode()
        approval_pin = store.retain(f"inputs/{sha256(raw_approval)}/method-approval.json", raw_approval)
    settings = Settings(bucket=args.bucket, snapshot_id=manifest["snapshot_id"], snapshot_files=files,
                        config=cfg, image_digest=args.image_digest, replay=args.replay,
                        archive_bucket=args.archive_bucket, publication_time=args.publication_time,
                        mlflow_app=args.mlflow_app, method_approval=approval_pin)
    raw = settings.model_dump_json().encode()
    print(store.retain(f"inputs/{hashlib.sha256(raw).hexdigest()}/settings.json", raw).model_dump_json())


if __name__ == "__main__":
    main()
