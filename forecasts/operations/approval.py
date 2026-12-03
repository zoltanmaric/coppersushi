"""Owner authorization for a training method deployed by the scheduler."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from forecasts.operations.artifacts import Artifacts, Nonempty, ObjectPin, Sha256
from forecasts.operations.settings import ImageDigest, Settings


class MethodApproval(BaseModel):
    """Review evidence binding an exact training configuration and runtime image."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    config_sha256: Sha256
    image_digest: ImageDigest
    historical_comparison: Nonempty
    staging_run: Nonempty
    decision: Literal["approved"]


def require_method_approval(store: Artifacts, settings: Settings, config: ObjectPin,
                            image_digest: ImageDigest) -> ObjectPin:
    """Verify the owner evidence attached to the exact configuration and image."""
    pin = settings.method_approval
    if pin is None:
        raise ValueError("Live promotion requires an owner-approved configuration and image")
    if pin.bucket != settings.bucket or pin.key != f"inputs/{pin.sha256}/method-approval.json":
        raise ValueError("Method approval must be an immutable record in the operations bucket")
    approval = MethodApproval.model_validate_json(store.pinned(pin).data)
    if approval.config_sha256 != config.sha256 or approval.image_digest != image_digest:
        raise ValueError("Fit configuration or image lacks the approved method review")
    return pin
