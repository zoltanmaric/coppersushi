"""Pinned configuration shared by release preparation and forecast jobs."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from forecasts.market import BERLIN, cutoff
from forecasts.operations.artifacts import Nonempty, ObjectPin, Sha256

type ImageDigest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]


type MLflowApp = Annotated[str, StringConstraints(pattern=r"^arn:aws[a-z-]*:sagemaker:[a-z0-9-]+:[0-9]{12}:mlflow-app/[a-zA-Z0-9-]+$")]


class Settings(BaseModel):
    """Fixed AWS execution inputs supplied to the workflow and authorized reader."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    bucket: Nonempty
    archive_bucket: Nonempty | None = None
    snapshot_id: Sha256
    snapshot_files: dict[str, ObjectPin]
    config: ObjectPin
    image_digest: ImageDigest
    mlflow_app: MLflowApp | None = None
    method_approval: ObjectPin | None = None
    replay: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")] | None = None
    publication_time: Annotated[str, StringConstraints(pattern=r"^(?:1[1-9]|2[0-3]):[0-5][0-9]$")] | None = None

    @model_validator(mode="after")
    def validate_policy(self) -> "Settings":
        prefix = f"snapshots/{self.snapshot_id}/"
        names = set(self.snapshot_files)
        if names not in ({"manifest.json", "prices.parquet"},
                         {"manifest.json", "prices.parquet", "weather.parquet", "demand.parquet"}):
            raise ValueError("Pin the snapshot manifest and every snapshot table")
        if any(pin.key != prefix + name for name, pin in self.snapshot_files.items()):
            raise ValueError("Snapshot pins must use canonical keys for the selected snapshot")
        if self.replay is None and self.archive_bucket is None:
            raise ValueError("Production requires the market archive")
        return self

    def registry_model(self) -> str:
        """Isolate historical replay promotions from the live model alias."""
        return "de-lu-day-ahead" if self.replay is None else f"de-lu-day-ahead-replay-{self.replay}"

    def deadline(self, delivery_day: date) -> datetime:
        """Resolve the explicit preceding-day Berlin publication SLA to UTC."""
        if self.publication_time is None:
            if self.replay is None:
                raise ValueError(f"Live issuance for {delivery_day} needs an agreed Berlin publication time")
            return cutoff(delivery_day)
        return datetime.combine(delivery_day - timedelta(days=1), time.fromisoformat(self.publication_time),
                                BERLIN).astimezone(timezone.utc)
