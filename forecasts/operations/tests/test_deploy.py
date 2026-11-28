"""Check that workflow deployment reads its source identity from the pinned image."""
import hashlib
from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import patch

from forecasts.operations.deploy import image_revision


class TestImageRevision(TestCase):
    def test_retagged_image_cannot_select_different_workflow_source(self) -> None:
        source = "b" * 40
        config = json.dumps({"config": {"Labels": {"org.opencontainers.image.revision": source}}}).encode()
        config_digest = "sha256:" + hashlib.sha256(config).hexdigest()
        manifest = json.dumps({"config": {"digest": config_digest}})
        digest = "sha256:" + hashlib.sha256(manifest.encode()).hexdigest()
        with patch("forecasts.operations.deploy.boto3.client") as client, patch("forecasts.operations.deploy.urlopen") as fetch:
            ecr = client.return_value
            ecr.batch_get_image.return_value = {"images": [{"imageManifest": manifest}]}
            ecr.get_download_url_for_layer.return_value = {"downloadUrl": "https://example.invalid/config"}
            for tag in (source, "a" * 40):
                with self.subTest(tag=tag):
                    ecr.describe_images.return_value = {"imageDetails": [{"imageTags": [tag]}]}
                    fetch.return_value = BytesIO(config)
                    if tag == source:
                        self.assertEqual(image_revision("forecast", digest), source)
                    else:
                        with self.assertRaisesRegex(ValueError, "embedded Git revision"):
                            image_revision("forecast", digest)
            ecr.get_download_url_for_layer.assert_called_with(repositoryName="forecast", layerDigest=config_digest)
