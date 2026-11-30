"""Verify the remote selection manifest against exact artifact versions."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from forecasts.execution.tracking import publish_selections
from forecasts.operations.artifacts import Artifacts, ObjectPin, sha256
from forecasts.operations.tests.test_jobs import VersionedS3


class SelectionArchiveTests(TestCase):
    def test_publish_retry_and_conflict(self) -> None:
        store = Artifacts(VersionedS3(datetime.now(timezone.utc)), "fixture", None)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "selections").mkdir()
            hashes = {}
            for name in ("selections/features.parquet", "selections/fit.parquet", "features.parquet",
                         "snapshot-manifest.json"):
                data = name.encode()
                (root / name).write_bytes(data)
                hashes[name] = sha256(data)
            manifest = {"run_id": "f" * 24, "config": {"snapshot_id": "fixture"}, "artifacts": hashes}
            pin = publish_selections(root, store, manifest)
            self.assertEqual(publish_selections(root, store, manifest), pin)
            remote = json.loads(store.pinned(ObjectPin.model_validate(pin)).data)
            self.assertEqual(remote["snapshot_id"], "fixture")
            for name, obj in remote["objects"].items():
                self.assertEqual(store.pinned(ObjectPin.model_validate(obj)).data, (root / name).read_bytes())
            (root / "features.parquet").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed before publication"):
                publish_selections(root, store, manifest)
            hashes["features.parquet"] = sha256(b"changed")
            with self.assertRaisesRegex(ValueError, "Pinned artifact changed"):
                publish_selections(root, store, manifest)
