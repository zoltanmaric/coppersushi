"""Owner authorization for a training method deployed by the scheduler."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from forecasts.operations.artifacts import Artifacts, Nonempty, ObjectPin, Sha256
from forecasts.operations.settings import ImageDigest, Settings


class SeedApproval(BaseModel):
    """The retained fit and independently witnessed edition approved as a seed."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    fit: ObjectPin
    delivery_date: date
    edition_sha256: Sha256


class MethodApproval(BaseModel):
    """Review evidence binding an exact training configuration and runtime image."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    config_sha256: Sha256
    image_digest: ImageDigest
    historical_comparison: Nonempty
    staging_run: Nonempty
    decision: Literal["approved"]
    seed: SeedApproval | None = None


def approved_seed(store: Artifacts, settings: Settings) -> SeedApproval | None:
    """Return the exact older fit named for seeding an empty registry, if any."""
    if settings.method_approval is None:
        return None
    _, approval = _read_approval(store, settings)
    return approval.seed


def require_method_approval(store: Artifacts, settings: Settings, config: ObjectPin,
                            image_digest: ImageDigest, *, empty_registry_fit: ObjectPin | None = None) -> ObjectPin:
    """Verify release approval and explicitly authorize any older seed fit."""
    pin, approval = _read_approval(store, settings)
    if approval.config_sha256 != config.sha256 or approval.image_digest != settings.image_digest:
        raise ValueError("Fit configuration or image lacks the approved method review")
    if image_digest != settings.image_digest:
        if empty_registry_fit is None or approval.seed is None or approval.seed.fit != empty_registry_fit:
            raise ValueError("Older fit requires an exact owner-approved seed pin and an empty registry")
    return pin


def _read_approval(store: Artifacts, settings: Settings) -> tuple[ObjectPin, MethodApproval]:
    pin = settings.method_approval
    if pin is None:
        raise ValueError("Live promotion requires an owner-approved configuration and image")
    if pin.bucket != settings.bucket or pin.key != f"inputs/{pin.sha256}/method-approval.json":
        raise ValueError("Method approval must be an immutable record in the operations bucket")
    return pin, MethodApproval.model_validate_json(store.pinned(pin).data)
