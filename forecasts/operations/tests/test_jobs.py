"""Exercise immutable issue authority and trusted remote timing."""
from typing import Any
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
from io import BytesIO
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from botocore.exceptions import ClientError
from mlflow.entities.model_registry import ModelVersion, ModelVersionTag
from mlflow.store.entities.paged_list import PagedList
from mlflow.pyfunc import PythonModelContext

from coppersushi.pipelines.market_data.resolution import Evidence, FORECAST_POLICY, PublishedPrice
from forecasts import daily
from forecasts.config import MODEL_METHOD, QUANTILES, RunConfig
from forecasts.inputs.fresh_sources import required_lag_dates
from forecasts.inputs.snapshot import canonical, identity
from forecasts.market import cutoff, quarters
from forecasts.model.coverage import STATIC_INPUT_POLICY
from forecasts.operations import jobs, observatory, registry, replay_issue
from forecasts.operations.approval import MethodApproval, SeedApproval
from forecasts.operations.artifacts import Artifacts, MissingArtifact, ObjectPin, ReleaseBusy, release_lock, sha256


class VersionedS3:
    """Minimal S3 with versioned reads and atomic If-None-Match writes."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.objects: dict[tuple[str, str], list[tuple[str, bytes, datetime]]] = {}
        self.lock = Lock()

    def put_object(self, *, Bucket: str, Key: str, Body: bytes,
                   IfNoneMatch: str | None = None, IfMatch: str | None = None, ChecksumSHA256: str | None = None,
                   ContentType: str | None = None, CacheControl: str | None = None) -> dict:
        assert (IfNoneMatch == "*") != (IfMatch is not None)
        if Key.startswith("data/forecasts/editions/"):
            assert ContentType == "application/json" and CacheControl == "public,max-age=300"
        else:
            assert ChecksumSHA256 or Key.startswith("model-release-locks/")
        with self.lock:
            if IfMatch is not None:
                self.assert_owner(Bucket, Key, IfMatch)
            elif (Bucket, Key) in self.objects:
                raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
            pin = self.stage(Bucket, Key, Body)
        return {"VersionId": pin.version_id, "ETag": sha256(Body)}

    def delete_object(self, *, Bucket: str, Key: str, IfMatch: str) -> None:
        with self.lock:
            self.assert_owner(Bucket, Key, IfMatch)
            del self.objects[Bucket, Key]

    def assert_owner(self, bucket: str, key: str, etag: str) -> None:
        if sha256(self.objects[bucket, key][-1][1]) != etag:
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "DeleteObject")

    def get_object(self, *, Bucket: str, Key: str, VersionId: str | None = None) -> dict:
        versions = self.objects.get((Bucket, Key), [])
        hits = [entry for entry in reversed(versions) if VersionId is None or entry[0] == VersionId]
        if not hits:
            raise ClientError({"Error": {"Code": "NoSuchVersion" if VersionId else "NoSuchKey"}}, "GetObject")
        version, raw, timestamp = hits[0]
        return {"VersionId": version, "Body": BytesIO(raw), "ETag": sha256(raw), "LastModified": timestamp}

    def list_objects_v2(self, *, Bucket: str, Prefix: str, MaxKeys: int) -> dict[str, list[dict[str, str]]]:
        keys = sorted(key for bucket, key in self.objects if bucket == Bucket and key.startswith(Prefix))
        return {"Contents": [{"Key": key} for key in keys[:MaxKeys]]}

    def get_paginator(self, operation: str) -> "VersionedS3":
        assert operation == "list_objects_v2"
        return self

    def paginate(self, *, Bucket: str, Prefix: str) -> list[dict]:
        return [self.list_objects_v2(Bucket=Bucket, Prefix=Prefix, MaxKeys=1000)]

    def stage(self, bucket: str, key: str, data: bytes) -> ObjectPin:
        versions = self.objects.setdefault((bucket, key), [])
        version = str(len(versions) + 1)
        versions.append((version, data, self.now))
        return ObjectPin(bucket=bucket, key=key, version_id=version, sha256=hashlib.sha256(data).hexdigest())


class TestReplayModel(TestCase):
    def test_batch_can_replay_the_same_delivery_date_twice(self) -> None:
        def issue(day: date, snapshot: Path, bundle: Path, output: Path, *, replay: bool) -> bool:
            self.assertTrue(replay)
            self.assertEqual(bundle, Path("bundle"))
            daily._write_edition(output, {"day": day.isoformat(), "snapshot": str(snapshot)})
            return True

        model = registry.ReplayModel()
        context = PythonModelContext({"bundle": "bundle"}, {})
        model.load_context(context)
        day = "2026-12-01"
        with patch.object(registry, "issue_day", side_effect=issue):
            editions = model.predict(context, [
                registry.ReplayRequest(delivery_date=day, snapshot="first"),
                registry.ReplayRequest(delivery_date=day, snapshot="second"),
            ])
        self.assertEqual([json.loads(edition) for edition in editions],
                         [{"day": day, "snapshot": "first"}, {"day": day, "snapshot": "second"}])


class TestOperations(TestCase):
    def setUp(self) -> None:
        self.day = date(2026, 12, 1)
        self.cutoff = cutoff(self.day)
        self.deadline = self.cutoff + timedelta(minutes=30)
        self.s3 = VersionedS3(self.cutoff)
        self.bucket = "operations"
        self.trace = {"workflow": "daily", "task": "task-123"}
        config = json.loads((Path(__file__).parents[2] / "run-config.json").read_bytes())
        self.config = RunConfig.from_dict(config)
        snapshot_id = config["snapshot_id"]
        pins = {}
        for name in ("manifest.json", "prices.parquet"):
            pins[name] = self.s3.stage(self.bucket, f"snapshots/{snapshot_id}/{name}", b"input")
        self.settings = jobs.Settings(bucket=self.bucket, archive_bucket="archive", snapshot_id=snapshot_id,
                                      snapshot_files=pins, publication_time="11:30", image_digest=f"sha256:{'a' * 64}",
                                      config=self.s3.stage(self.bucket, "inputs/run-config.json", canonical(config)))
        self.store = Artifacts(self.s3, self.bucket, None)
        self.authority = self._publish_fit_pointer(self.settings)
        s3 = patch.object(jobs.boto3, "client", return_value=self.s3)
        s3.start()
        self.addCleanup(s3.stop)
        clock = patch.object(jobs, "_now", side_effect=lambda: self.s3.now)
        clock.start()
        self.addCleanup(clock.stop)

    def test_registry_selection_pins_the_issued_version_across_alias_changes(self) -> None:
        from forecasts.operations import registry

        settings = self.settings.model_copy(update={
            "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
        })
        fit = self.store.get(jobs.fit_record_path(self.day)).pin
        original = registry.Registration(name=settings.registry_model(), version=1, fit=fit)
        with patch.object(registry, "approved", return_value=original) as fetch:
            self.assertEqual(jobs._issue_registration(self.store, settings, self.day), original)
            fetch.assert_called_once_with(settings.registry_model())
        self._publish_issue()
        with patch.object(registry, "approved", side_effect=RuntimeError("App unavailable")) as fetch:
            self.assertEqual(jobs._issue_registration(self.store, settings, self.day), original)
            witnessed = jobs.witness(settings, self.day, self.trace)
            self.assertEqual(witnessed["fit_receipt"]["registration"], original.model_dump(mode="json"))
            fetch.assert_not_called()

    def test_edition_authority_follows_original_release_mode(self) -> None:
        managed = self.settings.model_copy(update={
            "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
        })
        key = f"fits/selections/{self.day.isoformat()}.json"
        self._publish_issue()
        with self.assertRaisesRegex(MissingArtifact, key):
            jobs.witness(managed, self.day, self.trace)
        jobs.witness(self.settings, self.day, self.trace)

        repository = "example.dkr.ecr.eu-west-1.amazonaws.com/forecast"
        with patch.object(replay_issue.subprocess, "run") as docker:
            with self.assertRaisesRegex(MissingArtifact, key):
                replay_issue.replay_issued(managed, self.day, repository)
            docker.assert_not_called()
        with self.assertRaisesRegex(MissingArtifact, key):
            jobs.read(managed, self.day)

        # A stray selection cannot override an edition issued by a legacy S3-only release.
        self.s3.stage(self.bucket, key, b"not a selection for this release")
        self.assertNotIn("registration", jobs.read(self.settings, self.day)["fit_receipt"])

        def replay_container(command: list[str], *, check: bool) -> None:
            self.assertTrue(check)
            mount = command[command.index("--mount") + 1]
            root = Path(mount.removeprefix("type=bind,source=").removesuffix(",target=/replay"))
            self.assertTrue((root / "issued.json").is_file())
            (root / "verification.json").write_text('{"prices": 0.0, "reference": 0.0}')

        with patch.object(replay_issue.subprocess, "run", side_effect=replay_container):
            self.assertEqual(replay_issue.replay_issued(self.settings, self.day, repository),
                             {"prices": 0.0, "reference": 0.0})

    def test_registry_outage_and_failed_rollover_leave_dated_misses(self) -> None:
        from forecasts.operations import registry

        settings = self.settings.model_copy(update={
            "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
        })
        old = registry.Registration(name=settings.registry_model(), version=1, fit=ObjectPin(
            bucket=self.bucket, key="fits/2026-11.json", version_id="1", sha256="9" * 64))
        cases = (({"side_effect": RuntimeError("Registry unavailable")}, RuntimeError, "Registry unavailable"),
                 ({"return_value": old}, jobs.ApprovalPending, "requires fit month 2026-12-01"))
        for kwargs, error_type, reason in cases:
            with self.subTest(reason=reason), patch.object(registry, "approved", **kwargs):
                with self.assertRaisesRegex(error_type, reason):
                    jobs.issue(settings, self.day, self.trace)
        reports = [
            json.loads(versions[0][1])
            for (bucket, key), versions in self.s3.objects.items()
            if bucket == self.bucket and key.startswith(f"attempts/{self.day}/issue-") and key.endswith("/result.json")
        ]
        self.assertEqual(len(reports), 2)
        for report, (_, _, reason) in zip(reports, cases, strict=True):
            self.assertEqual((report["status"], report["day"]), ("failed", str(self.day)))
            self.assertIn(reason, report["reason"])
        self.assertNotIn((self.bucket, f"issues/{self.day}.json"), self.s3.objects)

    def test_model_release_is_serialized(self) -> None:
        name = self.settings.registry_model()
        with release_lock(self.store, name), ThreadPoolExecutor(max_workers=1) as pool:
            def attempt() -> None:
                with release_lock(self.store, name):
                    self.fail("A concurrent job acquired the release lock")

            with self.assertRaises(ReleaseBusy):
                pool.submit(attempt).result()
        with release_lock(self.store, name):
            self.assertIn((self.bucket, f"model-release-locks/{name}.json"), self.s3.objects)

    def test_method_approval_rejects_changed_settings_before_registration(self) -> None:
        from forecasts.operations import registry

        approval = MethodApproval(config_sha256="e" * 64, image_digest=self.settings.image_digest,
                                  historical_comparison="comparison", staging_run="rehearsal", decision="approved")
        with self.assertRaisesRegex(ValueError, "approved"):
            MethodApproval.model_validate(approval.model_dump() | {"decision": "rejected"})
        raw = approval.model_dump_json().encode()
        settings = self.settings.model_copy(update={
            "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
            "method_approval": self.store.retain(f"inputs/{sha256(raw)}/method-approval.json", raw),
        })
        pointer, fit, _ = jobs._resolve_fit(self.store, settings, self.day)
        with (TemporaryDirectory() as temporary, patch.object(registry, "approved", return_value=None),
              patch.object(registry, "register_bundle") as register):
            with self.assertRaisesRegex(ValueError, "lacks the approved method review"):
                jobs._approve_monthly_fit(self.store, settings, pointer, fit, Path(temporary), {})
            register.assert_not_called()

    def test_failed_registered_replay_retains_child_price_diagnostic(self) -> None:
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "registered.json"
            missing = {"delivery_date": str(self.day), "reason": "required_prices_unavailable_at_cutoff",
                       "input_manifest": {"prices": [{"interval": "2026-11-30T00:00:00+00:00", "kind": "missing"}]}}
            output.write_bytes(canonical(missing))
            command = ["issuer"]
            error = subprocess.CalledProcessError(1, command, stderr="issuer trace")
            with (patch.object(jobs, "checkout_identity", return_value=("a" * 40, False)),
                  patch.object(jobs.subprocess, "run", side_effect=error),
                  self.assertRaises(subprocess.CalledProcessError)):
                with jobs._attempt(self.store, self.settings, self.day, "fit", self.trace) as report:
                    jobs._run_registered_replay(command, output, report)
        result = json.loads(self.store.get(f"{report['attempt_path']}/result.json").data)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["validation_failure"]["edition"], missing)
        self.assertEqual(result["validation_failure"]["stderr"], "issuer trace")

    def test_empty_registry_seeds_only_the_approved_older_fit_and_compares_its_witness(self) -> None:
        self._publish_issue()
        jobs.witness(self.settings, self.day, self.trace)
        edition = self.store.get(f"issues/{self.day.isoformat()}.json")
        fit = self.store.get(jobs.fit_record_path(self.day)).pin
        image = f"sha256:{'b' * 64}"
        name = self.settings.registry_model()
        registration = registry.Registration(name=name, version=1, fit=fit)

        def release(seed: SeedApproval | None, release_image: str = image) -> jobs.Settings:
            approval = MethodApproval(config_sha256=self.settings.config.sha256, image_digest=release_image,
                                      historical_comparison="comparison", staging_run="rehearsal",
                                      decision="approved", seed=seed)
            raw = approval.model_dump_json().encode()
            return self.settings.model_copy(update={
                "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
                "image_digest": release_image,
                "method_approval": self.store.retain(f"inputs/{sha256(raw)}/method-approval.json", raw),
            })

        def reproduce(command: list[str], output: Path, report: jobs.Report) -> None:
            reference = Path(command[command.index("--saved-reference") + 1])
            saved = daily.ReconstructedEdition.model_validate_json(reference.read_bytes())
            self.assertEqual(saved.quarters, daily.IssuedEdition.model_validate_json(edition.data).quarters)
            self.assertEqual(command[command.index("--delivery-date") + 1], str(self.day))
            output.write_bytes(reference.read_bytes())

        seed = SeedApproval(fit=fit, delivery_date=self.day, edition_sha256=edition.pin.sha256)
        with (patch.object(registry, "approved", return_value=None),
              patch.object(registry, "register_bundle", return_value=registration) as register,
              patch.object(registry.mlflow, "MlflowClient"),
              patch.object(jobs, "_registered_bundle", return_value=Path("downloaded")),
              patch.object(jobs, "_run_registered_replay", side_effect=reproduce),
              patch.object(registry, "promote") as promote):
            with self.assertRaisesRegex(ValueError, "exact owner-approved seed"):
                jobs.fit(release(None), self.day, self.trace)
            with self.assertRaisesRegex(ValueError, "empty registry with witnessed forecasts"):
                jobs.fit(release(None, release_image=self.settings.image_digest), self.day, self.trace)
            register.assert_not_called()
            with self.assertRaisesRegex(ValueError, "Witnessed seed edition digest disagrees"):
                jobs.fit(release(seed.model_copy(update={"edition_sha256": "c" * 64})), self.day, self.trace)
            promote.assert_not_called()
            report = jobs.fit(release(seed), self.day, self.trace)
            self.assertEqual(report["release_validation"]["seed"], seed.model_dump(mode="json"))
            self.assertEqual(report["release_validation"]["max_absolute_difference"],
                             {"prices": 0.0, "reference": 0.0})
            promote.assert_called_once_with(registration)

    def test_candidate_validation_failure_links_registry_number_to_dated_attempt(self) -> None:
        approval = MethodApproval(config_sha256=self.settings.config.sha256, image_digest=self.settings.image_digest,
                                  historical_comparison="comparison", staging_run="rehearsal", decision="approved")
        raw = approval.model_dump_json().encode()
        settings = self.settings.model_copy(update={
            "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
            "method_approval": self.store.retain(f"inputs/{sha256(raw)}/method-approval.json", raw),
        })
        pointer, fit, _ = jobs._resolve_fit(self.store, settings, self.day)
        candidate = registry.Registration(name=settings.registry_model(), version=2, fit=pointer.pin)
        self.store.create(f"fits/references/{fit.run_id}.json", b"saved reference")
        with (TemporaryDirectory() as temporary, patch.object(registry, "approved", return_value=None),
              patch.object(registry, "register_bundle", return_value=candidate),
              patch.object(registry.mlflow, "MlflowClient") as tracking,
              patch.object(jobs, "_registered_bundle", side_effect=ValueError("registered bundle checksum mismatch")),
              patch.object(registry, "promote") as promote):
            with self.assertRaisesRegex(ValueError, "registered bundle checksum mismatch"):
                with jobs._attempt(self.store, settings, self.day, "fit", self.trace) as report:
                    jobs._approve_monthly_fit(self.store, settings, pointer, fit, Path(temporary), report)
            promote.assert_not_called()
        tags = tracking.return_value.set_model_version_tag
        name, version, tag, details = tags.call_args.args
        self.assertEqual((name, version, tag), (candidate.name, "2", "release_validation_failure"))
        result = json.loads(self.store.get(f"{json.loads(details)['attempt']}/result.json").data)
        self.assertEqual(result["registration"], candidate.model_dump(mode="json"))
        self.assertEqual(result["reason"], "registered bundle checksum mismatch")

    def test_registration_lookup_follows_later_pages(self) -> None:
        fit = self.store.get(jobs.fit_record_path(self.day)).pin
        name = "test-model"
        recent = ModelVersion(name, "2", 0)
        older = ModelVersion(name, "1", 0, tags=[ModelVersionTag("fit_pin", fit.model_dump_json())])
        with patch.object(registry.mlflow, "MlflowClient") as factory:
            search = factory.return_value.search_model_versions
            search.side_effect = [PagedList([recent], "next"), PagedList([older], None)]
            self.assertEqual(registry.registration_for_fit(name, fit), registry.Registration(name=name, version=1, fit=fit))
            self.assertEqual([call.kwargs["page_token"] for call in search.call_args_list], [None, "next"])

    def test_registered_archive_reference_is_portable_and_has_an_example(self) -> None:
        import mlflow

        fit_pin = self.store.get(jobs.fit_record_path(self.day)).pin
        original_tracking = mlflow.get_tracking_uri()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            mlflow.set_tracking_uri(f"sqlite:///{root / 'registry.db'}")
            self.addCleanup(mlflow.set_tracking_uri, original_tracking)
            client = mlflow.MlflowClient()
            client.create_experiment("reference", artifact_location=(root / "artifacts").as_uri())
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "model").write_text("frozen bundle")
            reference = root / "reference.json"
            archive = self._edition()
            archive.update(status="reconstructed", mode="reconstruction", issued_at=None,
                           deadline=archive["input_cutoff"])
            reference.write_bytes(canonical(archive))
            expected = sha256(reference.read_bytes())
            example = registry.ReplayRequest(delivery_date=self.day.isoformat(), registered_reference=True)

            def issue(day: date, snapshot: Path | None, run: Path, output: Path, *,
                      replay: bool, saved_issue: daily.ReconstructedEdition) -> bool:
                self.assertIsNone(snapshot)
                self.assertTrue(replay)
                self.assertEqual(saved_issue.delivery_date, day)
                self.assertEqual((run / "model").read_text(), "frozen bundle")
                daily._write_edition(output, saved_issue.model_dump(mode="json"))
                return True

            with patch.object(registry, "issue_day", side_effect=issue):
                model = registry.register_bundle("reference", "reference", fit_pin, bundle, example, "a" * 40,
                                                 reference=reference)
                self.assertEqual(registry.register_bundle("reference", "reference", fit_pin, bundle, example, "a" * 40,
                                                          reference=reference), model)
                reference.unlink()
                destination = root / "download"
                destination.mkdir()
                loaded_bundle = registry.download(model, destination, reference_sha256=expected)
                self.assertEqual((loaded_bundle / "model").read_text(), "frozen bundle")
                loaded = mlflow.pyfunc.load_model(f"models:/{model.name}/{model.version}")
                examples = loaded.metadata.load_input_example()
                self.assertEqual(examples, [{"delivery_date": self.day.isoformat(), "registered_reference": True}])
                self.assertEqual(len([*loaded.predict(examples, params=None)]), 1)
                self.assertEqual(loaded.metadata.signature.outputs.inputs[0].type.name, "string")

    def test_replacement_retains_two_distinct_fits_for_same_month(self) -> None:
        settings = self.settings.model_copy(update={
            "mlflow_app": "arn:aws:sagemaker:eu-west-1:123456789012:mlflow-app/example",
        })
        original, original_fit, _ = jobs._resolve_fit(self.store, settings, self.day)
        _, files = self._bundle_files(settings)
        model_file = f"models/{self.day}/prices.cbm"
        files[model_file] = b"distinct model bytes"
        manifest = json.loads(files["manifest.json"])
        del manifest["run_id"]
        manifest["artifacts"][model_file] = sha256(files[model_file])
        files["manifest.json"] = canonical(dict(manifest, run_id=identity(manifest)[:24]))
        def train(day: date, snapshot: Path, config: RunConfig, bundle: Path, **kwargs: Any) -> str:
            self.assertEqual((day, config), (self.day, self.config))
            for name, content in files.items():
                path = bundle / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            return identity(manifest)[:24]

        with (patch.object(jobs, "checkout_identity", return_value=("a" * 40, False)),
              patch.object(jobs, "_snapshot", return_value=Path("pinned-snapshot")),
              patch.object(jobs, "fit_bundle", side_effect=train) as train_once,
              patch.object(jobs, "_approve_monthly_fit",
                           side_effect=[RuntimeError("registration response lost"), None]) as approve):
            reason = "corrected training evidence"
            with self.assertRaisesRegex(RuntimeError, "registration response lost"):
                jobs.fit(settings, self.day, self.trace, reason=reason)
            first_pin = approve.call_args.args[2].pin
            report = jobs.fit(settings, self.day, self.trace, reason=reason)
            self.assertEqual(approve.call_args.kwargs["reason"], reason)
            self.assertEqual(approve.call_args.args[2].pin, first_pin)
            train_once.assert_called_once()
        replacement = ObjectPin.model_validate(report["fit"])
        _, selected, _ = jobs._resolve_fit(self.store, settings, self.day, pin=replacement)
        self.assertNotEqual(selected.model_version_id, original_fit.model_version_id)
        self.assertEqual(self.store.get(jobs.fit_record_path(self.day)).pin, original.pin)
        self.assertEqual(jobs._resolve_fit(self.store, settings, self.day, pin=original.pin)[1], original_fit)
        import mlflow
        from forecasts.operations import registry, rollback_model

        old_tracking = mlflow.get_tracking_uri()
        with TemporaryDirectory() as temporary:
            uri = f"sqlite:///{Path(temporary) / 'registry.db'}"
            mlflow.set_tracking_uri(uri)
            self.addCleanup(mlflow.set_tracking_uri, old_tracking)
            with patch.object(mlflow, "set_tracking_uri"):
                client = mlflow.MlflowClient()
                name = settings.registry_model()
                client.create_experiment(name, artifact_location=(Path(temporary) / "artifacts").as_uri())
                client.create_registered_model(name)
                for pin in (original.pin, replacement):
                    version = client.create_model_version(name, Path(temporary).as_uri(), tags={
                        "fit_pin": pin.model_dump_json(), "release_validation": "verified",
                    })
                    registry.promote(registry.Registration(name=name, version=int(version.version), fit=pin))
                newer = jobs._issue_registration(self.store, settings, self.day)
                self.assertEqual(newer.fit, replacement)
                def lose_response(selected: registry.Registration) -> None:
                    client.set_registered_model_alias(name, "champion", str(selected.version))
                    raise TimeoutError("App committed rollback but the response was lost")

                with patch.object(rollback_model, "datetime", wraps=datetime) as clock:
                    clock.now.return_value = self.cutoff
                    with (patch.object(rollback_model, "promote", side_effect=lose_response),
                          self.assertRaisesRegex(TimeoutError, "response was lost")):
                        rollback_model.rollback(settings, 1, "Restore prior validated same-month fit")
                    experiment = client.get_experiment_by_name(name)
                    assert experiment is not None
                    failed, = client.search_runs([experiment.experiment_id],
                                                 filter_string="tags.target_version = '1'")
                    self.assertEqual(failed.info.status, "FAILED")
                    with self.assertRaisesRegex(ValueError, "version earlier"):
                        rollback_model.rollback(settings, 1, "Unrelated no-op")
                    older = rollback_model.rollback(settings, 1, "Restore prior validated same-month fit")
                    self.assertEqual(client.get_run(failed.info.run_id).info.status, "FINISHED")
                    self.assertEqual(len(client.search_runs([experiment.experiment_id],
                                                           filter_string="tags.target_version = '1'")), 1)
                self.assertEqual(older.fit, original.pin)
                self.assertEqual(registry.approved(name), older)
                self.assertEqual(jobs._issue_registration(self.store, settings, self.day), newer)
                self.assertEqual(jobs._issue_registration(self.store, settings, self.day + timedelta(days=1)), older)


    def test_witness_rejects_forecast_naming_another_model_version(self) -> None:
        key = f"issues/{self.day}.json"
        _, fit, _ = jobs._resolve_fit(self.store, self.settings, self.day.replace(day=1))
        edition = self._edition() | {"model_version_id": fit.model_version_id}
        self.s3.stage(self.bucket, key, canonical(edition))
        jobs.witness(self.settings, self.day, self.trace)
        edition["model_version_id"] = "2026-12-01-de-lu-day-ahead-0000000000000000"
        self.s3.stage(self.bucket, key, canonical(edition))
        with self.assertRaisesRegex(ValueError, "disagrees with its immutable fit"):
            jobs.witness(self.settings, self.day, self.trace)

    def test_fit_pointer_with_explicit_version_must_match_pinned_manifest(self) -> None:
        key = jobs.fit_record_path(self.day)
        wire = json.loads(self.store.get(key).data)
        self.assertNotIn("model_version_id", wire)
        wire["model_version_id"] = "2026-12-01-de-lu-day-ahead-0000000000000000"
        self.s3.stage(self.bucket, key, canonical(wire))
        with self.assertRaisesRegex(ValueError, "Fit pointer and model version disagree"):
            jobs.fit(self.settings, self.day, self.trace)

    def test_conditional_witness_and_read_require_matching_version(self) -> None:
        self._publish_issue()
        with self.assertRaisesRegex(MissingArtifact, r"receipts/2026-12-01.json"):
            jobs.read(self.settings, self.day)
        with ThreadPoolExecutor(max_workers=2) as pool:
            observed = list(pool.map(lambda _: jobs.witness(self.settings, self.day, self.trace), range(2)))
        self.assertEqual(observed[0]["availability"], observed[1]["availability"])
        self.assertEqual(len(self.s3.objects[self.bucket, "receipts/2026-12-01.json"]), 1)

        self.s3.now = self.deadline + timedelta(hours=2)
        accepted = jobs.read(self.settings, self.day)
        self.assertEqual(accepted["run_id"], self.authority.run_id)
        self.assertEqual(accepted["model_version_id"], accepted["fit_receipt"]["model_version_id"])
        self.assertEqual(accepted["selected_model"], "catboost-price-lags")
        self.assertEqual(accepted["availability"]["edition_version_id"], "1")
        changed = self._edition()
        changed["quarters"][-1]["reference"][-1] += 1
        self.s3.stage(self.bucket, "issues/2026-12-01.json", canonical(changed))
        with self.assertRaisesRegex(ValueError, "receipt version, digest"):
            jobs.read(self.settings, self.day)

    def test_receipt_write_crossing_deadline_is_a_dated_miss(self) -> None:
        self._publish_issue()
        put = self.s3.put_object

        def delayed_receipt(**request: Any) -> dict:
            if request["Key"].startswith("receipts/"):
                self.s3.now = self.deadline + timedelta(seconds=1)
            return put(**request)

        with patch.object(self.s3, "put_object", side_effect=delayed_receipt):
            with self.assertRaisesRegex(ValueError, "receipt reached S3 after the deadline"):
                jobs.witness(self.settings, self.day, self.trace)
        with self.assertRaisesRegex(ValueError, str(self.day)):
            jobs.read(self.settings, self.day)

    def test_public_edition_requires_receipt_and_is_recoverable_after_deadline(self) -> None:
        self._publish_issue()
        key = f"data/forecasts/editions/{self.day}.json"
        with self.assertRaises(MissingArtifact):
            observatory.publish(self.settings, self.day)
        self.assertNotIn(("archive", key), self.s3.objects)
        witnessed = jobs.witness(self.settings, self.day, self.trace)
        self.s3.now = self.deadline + timedelta(hours=2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(lambda _: observatory.publish(self.settings, self.day), range(2))),
                             [key, key])
        [(version, body, _)] = self.s3.objects["archive", key]
        edition = json.loads(body)
        self.assertEqual(set(edition), {"date", "deadline", "issued", "observed", "edition_sha256",
                                        "fit", "quantiles", "points"})
        self.assertEqual(edition["observed"], witnessed["availability"]["observed_at"])
        self.assertEqual(edition["fit"], self.authority.run_id)
        self.assertEqual(date.fromisoformat(edition["date"]), self.day)
        self.assertEqual(datetime.fromisoformat(edition["deadline"]), self.deadline)
        self.assertEqual(len(edition["points"]), len(witnessed["quarters"]))
        for point, verified in zip(edition["points"], witnessed["quarters"], strict=True):
            self.assertEqual(set(point), {"utc", "clock", "q", "actual"})
            self.assertIsNone(point["actual"])
            self.assertEqual(datetime.fromisoformat(point["utc"]), datetime.fromisoformat(verified["delivery_utc"]))
            self.assertEqual(point["q"], {"prices": verified["prices"], "reference": verified["reference"]})
        self.s3.stage("archive", key, b"{}")
        with self.assertRaisesRegex(ValueError, "differs for 2026-12-01"):
            observatory.publish(self.settings, self.day)
        replay = self.settings.model_copy(update={"replay": "test"})
        with self.assertRaisesRegex(ValueError, "live forecast"):
            observatory.publish(replay, self.day)

    def test_late_publication_or_first_get_leave_dated_misses(self) -> None:
        for delay in ("write", "read"):
            with self.subTest(delay=delay):
                self.s3.objects.pop((self.bucket, "issues/2026-12-01.json"), None)
                self.s3.now = self.deadline if delay == "write" else self.cutoff
                self._publish_issue()
                self.s3.now = self.deadline + timedelta(seconds=1)
                expression = "Invalid S3 publication" if delay == "write" else "first validated read finished after"
                with self.assertRaisesRegex(ValueError, expression):
                    jobs.witness(self.settings, self.day, self.trace)
                with self.assertRaisesRegex(MissingArtifact, "receipts/"):
                    jobs.check(self.settings, self.day, self.trace)
        misses = [json.loads(versions[0][1]) for (bucket, key), versions in self.s3.objects.items()
                  if bucket == self.bucket and key.startswith("attempts/2026-12-01/") and key.endswith("/result.json")]
        self.assertEqual(len(misses), 4)
        self.assertTrue(all(item["status"] == "failed" for item in misses))

    def test_fit_commits_pointer_after_complete_verified_bundle(self) -> None:
        day = self.day
        self.s3.objects.pop((self.bucket, f"fits/{day:%Y-%m}.json"))
        snapshot_id = self.settings.snapshot_id
        prefix = f"snapshots/{snapshot_id}"
        prices = self.s3.stage(self.bucket, f"{prefix}/prices.parquet", b"snapshot prices")
        snapshot = canonical({"snapshot_id": snapshot_id, "files": {"prices": {
            "file": "prices.parquet", "key": prices.key, "sha256": prices.sha256,
        }}})
        manifest = self.s3.stage(self.bucket, f"{prefix}/manifest.json", snapshot)
        settings = self.settings.model_copy(update={"snapshot_files": {"manifest.json": manifest, "prices.parquet": prices}})
        self.s3.stage(self.bucket, prices.key, b"later prices")

        def fake_fit(fit_day: date, pinned_snapshot: Path, config: RunConfig, output: Path, **kwargs: Any) -> str:
            self.assertEqual((pinned_snapshot / "manifest.json").read_bytes(), snapshot)
            self.assertEqual((pinned_snapshot / "prices.parquet").read_bytes(), b"snapshot prices")
            self.assertEqual(config, self.config)
            self.assertEqual(fit_day, day)
            self.assertEqual(kwargs["archive_bucket"], settings.archive_bucket)
            run_id, files = self._bundle_files(settings)
            for name, raw in files.items():
                candidate = output / name
                candidate.parent.mkdir(parents=True, exist_ok=True)
                candidate.write_bytes(raw)
            return run_id

        with (patch.object(jobs, "fit_bundle", side_effect=fake_fit) as scientific_fit,
              patch.object(jobs, "checkout_identity", return_value=("a" * 40, False))):
            first = jobs.fit(settings, day, self.trace)
            second = jobs.fit(settings, day, self.trace)
        scientific_fit.assert_called_once()
        self.assertEqual(first["fit"], second["fit"])
        self.assertEqual(first["model_hashes"], second["model_hashes"])
        key = self.bucket, f"fits/{day:%Y-%m}.json"
        self.assertNotIn("model_version_id", json.loads(self.s3.objects[key][0][1]))
        self.assertRegex(first["model_version_id"], rf"^{day}-de-lu-day-ahead-[0-9a-f]{{16}}$")
        authority = jobs.FitAuthority.model_validate_json(self.s3.objects[key][0][1])
        self.assertEqual(authority.snapshot_files["prices.parquet"].version_id, prices.version_id)
        self.assertEqual(authority.run_id, first["run_id"])
        self.assertTrue(all(self.store.pinned(pin).pin == pin for pin in authority.files.values()))

    def test_first_day_writers_contend_on_one_key_and_later_fits_are_distinct(self) -> None:
        first = self.day
        second = first + timedelta(days=1)
        legacy = jobs.fit(self.settings, first, self.trace)
        self.assertEqual(legacy["fit"]["key"], f"fits/{first:%Y-%m}.json")
        self.assertEqual(jobs.fit_record_path(first), legacy["fit"]["key"])
        with self.assertRaises(MissingArtifact) as absent:
            jobs._resolve_fit(self.store, self.settings, second)
        self.assertEqual(absent.exception.key, f"fits/{second.isoformat()}.json")

        self.assertIsNone(self.store.create(jobs.fit_record_path(first), b"competing first-day fit"))
        second_fit = self._publish_fit_pointer(self.settings, fit_day=second)
        for day, expected in [(first, self.authority), (second, second_fit)]:
            pointer, authority, _ = jobs._resolve_fit(self.store, self.settings, day)
            self.assertEqual(pointer.pin.key, jobs.fit_record_path(day))
            self.assertEqual(authority.model_dump(exclude={"model_version_id"}), expected.model_dump(exclude={"model_version_id"}))
            self.assertRegex(authority.model_version_id or "", rf"^{day}-de-lu-day-ahead-[0-9a-f]{{16}}$")

    def test_fit_artifacts_resolve_pinned_versions_during_issue(self) -> None:
        name = f"models/{self.day}/prices.cbm"
        original_pin = self.authority.files[name]
        self.s3.stage(self.bucket, original_pin.key, b"unapproved later version")

        def fake_issue(day: date, snapshot: Path | None, run: Path, output: Path, **kwargs: Any) -> bool:
            self.assertEqual((run / name).read_bytes(), b"bundle artifact")
            self.assertEqual(day, self.day)
            self.assertIsNone(snapshot)
            self.assertEqual(kwargs["publication_deadline"], self.deadline)
            _, fit, _ = jobs._resolve_fit(self.store, self.settings, day)
            output.write_bytes(canonical(self._edition() | {"model_version_id": fit.model_version_id,
                                                            "selected_model": "catboost-price-lags"}))
            return True

        self.s3.now = self.cutoff + timedelta(seconds=1)
        with (patch.object(jobs.daily, "issue_day", side_effect=fake_issue),
              ThreadPoolExecutor(max_workers=2) as pool):
            first, second = pool.map(lambda _: jobs.issue(self.settings, self.day, self.trace), range(2))
        self.assertNotEqual(first["won"], second["won"])
        self.assertEqual(first["issue"], second["issue"])
        wire = json.loads(self.store.get(f"issues/{self.day}.json").data)
        self.assertNotIn("model_version_id", wire)
        self.assertNotIn("selected_model", wire)
        self.assertEqual(first["model_version_id"], second["model_version_id"])

        self.s3.objects.pop((self.bucket, original_pin.key))
        with self.assertRaisesRegex(MissingArtifact, r"prices.cbm version 1"):
            jobs.issue(self.settings, self.day, self.trace)

    def test_put_that_completes_after_deadline_never_becomes_authoritative(self) -> None:
        def fake_issue(day: date, snapshot: Path | None, run: Path, output: Path, **kwargs: Any) -> bool:
            output.write_bytes(canonical(self._edition()))
            return True

        put = self.s3.put_object

        def slow_put(**request: Any) -> dict:
            if request["Key"].startswith("issues/"):
                self.assertLess(self.s3.now, self.deadline)
                self.s3.now = self.deadline + timedelta(seconds=1)
            return put(**request)

        self.s3.now = self.deadline - timedelta(seconds=1)
        with (patch.object(jobs.daily, "issue_day", side_effect=fake_issue),
              patch.object(self.s3, "put_object", side_effect=slow_put),
              self.assertRaisesRegex(ValueError, "S3 issue publication missed")):
            jobs.issue(self.settings, self.day, self.trace)
        with self.assertRaisesRegex(ValueError, "Invalid S3 publication"):
            jobs.witness(self.settings, self.day, self.trace)
        self.assertNotIn((self.bucket, f"receipts/{self.day}.json"), self.s3.objects)

    def test_replay_requires_its_namespace_and_exact_dst_grid(self) -> None:
        for day, count in ((date(2026, 3, 29), 92), (date(2026, 10, 25), 100)):
            with self.subTest(day=day):
                self.day = day
                replay = self.settings.model_copy(update={"replay": "parity", "archive_bucket": None})
                self.authority = self._publish_fit_pointer(replay)
                edition = self._edition(replay=True)
                path = f"replays/parity/issues/{day}.json"
                self.s3.stage(self.bucket, path, canonical(edition))
                self.assertEqual(len(jobs.read(replay, day)["quarters"]), count)
                self.assertNotIn((self.bucket, f"issues/{day}.json"), self.s3.objects)
                edition["quarters"].pop()
                self.s3.stage(self.bucket, path, canonical(edition))
                with self.assertRaisesRegex(ValueError, "missing quarters"):
                    jobs.read(replay, day)

    def _bundle_files(self, settings: jobs.Settings, *, fit_day: date | None = None) -> tuple[str, dict[str, bytes]]:
        day = fit_day or self.day.replace(day=1)
        rows = sum(1 for _ in quarters(self.config.train_start, day))
        model_dir = f"models/{day}"
        files = {name: b"bundle artifact" for name in
                 ("snapshot-manifest.json", f"{model_dir}/reference.json",
                  f"{model_dir}/failures.json", f"{model_dir}/prices.cbm")}
        files["config.json"] = canonical(self.config.to_dict())
        if settings.archive_bucket is not None:
            files.update({"coverage.json": b"coverage", "selections.parquet": b"selections"})
        checksums = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        manifest = {"kind": "monthly_fit", "fit_day": day.isoformat(), "fit_cutoff_utc": cutoff(day).isoformat(),
                    "code_revision": "a" * 40, "exploratory": False, "input_policy": STATIC_INPUT_POLICY,
                    "artifacts": checksums, "config": self.config.to_dict(), "model_method": MODEL_METHOD,
                    "training_rows": rows, "expected_training_rows": rows}
        run_id = identity(manifest)[:24]
        files["manifest.json"] = canonical(dict(manifest, run_id=run_id))
        return run_id, files

    def _publish_fit_pointer(self, settings: jobs.Settings, *, fit_day: date | None = None) -> jobs.FitAuthority:
        day = fit_day or self.day.replace(day=1)
        run_id, files = self._bundle_files(settings, fit_day=day)
        store = Artifacts(self.s3, self.bucket, settings.replay)
        pins = {name: store.retain(f"bundles/{run_id}/{name}", raw) for name, raw in files.items()}
        authority = jobs.FitAuthority(fit_day=day, fit_cutoff=cutoff(day), run_id=run_id,
                                     image_digest=settings.image_digest, revision="a" * 40,
                                     snapshot_id=settings.snapshot_id, snapshot_files=settings.snapshot_files,
                                     config=settings.config, archive_bucket=settings.archive_bucket, files=pins, trace=self.trace)
        key = jobs.fit_record_path(day) if fit_day else f"fits/{day:%Y-%m}.json"
        store.create(key, canonical(authority.model_dump(mode="json", exclude={"model_version_id"})))
        return authority

    def _publish_issue(self) -> None:
        self.store.create(f"issues/{self.day}.json", canonical(self._edition()))

    def _edition(self, *, replay: bool = False) -> dict:
        day = self.day
        selected = cutoff(day)
        prices = [0.0] * len(QUANTILES)
        edition: dict[str, Any] = {"delivery_date": day.isoformat(), "fit_month": day.replace(day=1).isoformat(),
                   "created_at": selected.isoformat(), "input_cutoff": selected.isoformat(),
                   "training_snapshot_id": self.settings.snapshot_id, "run_id": self.authority.run_id,
                   "run_manifest_sha256": self.authority.files["manifest.json"].sha256,
                   "prediction_revision": "a" * 40, "pixi_lock_sha256": "b" * 64, "method": MODEL_METHOD,
                   "source_sha256": {"daily.py": "c" * 64}, "quantiles": QUANTILES,
                   "quarters": [{"delivery_utc": ts.isoformat(), "prices": prices.copy(), "reference": prices.copy()}
                                for ts in quarters(day, day + timedelta(days=1))]}
        if replay:
            edition.update(status="reconstructed", mode="reconstruction", issued_at=None,
                           deadline=selected.isoformat(), snapshot_id=self.settings.snapshot_id)
        else:
            evidence = [
                PublishedPrice(zone="DE-LU", interval=ts, policy_id=FORECAST_POLICY.id, price=Decimal(40), evidence=(
                    Evidence(publisher="entsoe", attempt_id=UUID(int=lag.toordinal()), edition_key=f"edition-{lag}",
                             interval=ts, zone="DE-LU", destination=None, value=Decimal(40),
                             received_at=selected, visible_at=selected, source_updated_at=None, upstream_source=None),
                )).model_dump(mode="json")
                for lag in required_lag_dates(day)
                for ts in quarters(lag, lag + timedelta(days=1))
            ]
            edition.update(status="issued", mode="live", issued_at=selected.isoformat(),
                           deadline=self.deadline.isoformat(), input_manifest={
                               "policy": FORECAST_POLICY.id, "cutoff": selected.isoformat(), "prices": evidence})
        return edition
