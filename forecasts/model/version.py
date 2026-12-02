"""Stable model-version identity across training, replay and issuance."""
from datetime import date, datetime

from forecasts.inputs.snapshot import identity


def version_fingerprint(files_sha256: dict[str, str], snapshot_id: str, train_start: date,
                        first_delivery_day: date, cutoff: datetime, training_rows: int) -> str:
    return identity({"files_sha256": files_sha256, "snapshot_id": snapshot_id,
                     "train_start": train_start.isoformat(), "fit_day": first_delivery_day.isoformat(),
                     "fit_cutoff": cutoff.isoformat(), "training_rows": training_rows})


def version_id(first_delivery_day: date, fingerprint: str) -> str:
    return f"{first_delivery_day.isoformat()}-de-lu-day-ahead-{fingerprint[:16]}"


PRICE_MODEL = "catboost-price-lags"
SEASONAL_MODEL = "seasonal-reference"
