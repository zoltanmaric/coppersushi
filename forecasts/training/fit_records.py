"""Published fit provenance and the partitioned training evidence used to verify it."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Annotated

from catboost import CatBoostRegressor
from pandera.typing.polars import DataFrame
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from forecasts.config import RunConfig
from forecasts.date_range import DateRange
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions
from forecasts.model.contracts import Reference
from forecasts.model.tables import TrainingRows
from forecasts.model.version import version_fingerprint, version_id


TRAIN_MODEL_VERSIONS_NAMESPACE = "train_model_versions"


type TrainingPriceActualsByWindow = dict[str, Callable[[], DataFrame[PriceVersions]]]
type TrainingExamplesByWindow = dict[str, Callable[[], DataFrame[TrainingRows]]]

Fingerprint = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class FoldReport(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    first_delivery_day: date
    end_exclusive: date
    fit_cutoff: AwareDatetime
    training_rows: int = Field(gt=0)
    reference: Reference
    fit_failures: dict[str, str]

    def scoring_record(self) -> Report:
        return dict(first_delivery_day=self.first_delivery_day.isoformat(), end_exclusive=self.end_exclusive.isoformat(),
                    fit_cutoff=self.fit_cutoff.isoformat(), training_rows=self.training_rows,
                    reference=self.reference, fit_failures=self.fit_failures)


class FitRecord(FoldReport):
    """Provenance required before native model bytes can serve a forecast."""
    published_at: AwareDatetime | None = None
    train_start: date
    snapshot_id: Fingerprint
    features_sha256: Fingerprint | None = None
    price_revisions_sha256: Fingerprint | None = None
    config_sha256: Fingerprint
    files_sha256: dict[str, Fingerprint]

    @property
    def model_fingerprint(self) -> str:
        return version_fingerprint(self.files_sha256, self.snapshot_id, self.train_start, self.first_delivery_day,
                                   self.fit_cutoff, self.training_rows)

    @property
    def model_version_id(self) -> str:
        return version_id(self.first_delivery_day, self.model_fingerprint)

    def published_forecast_period(self, config: RunConfig) -> DateRange:
        return DateRange(start=max(config.evaluation_start, self.first_delivery_day), end_exclusive=self.end_exclusive)

    def preview_fields(self) -> Report:
        return {"model_version_id": self.model_version_id, **self.model_dump(mode="json")}


@dataclass(frozen=True)
class LoadedFit:
    record: FitRecord
    files: dict[str, bytes]
    forecast_period: DateRange

    @cached_property
    def models(self) -> dict[str, CatBoostRegressor]:
        """Decode each verified native model once when this fit serves predictions."""
        return {Path(name).stem: CatBoostRegressor().load_model(blob=payload)
                for name, payload in self.files.items() if name.endswith(".cbm")}

    @property
    def reference(self) -> Reference:
        return self.record.reference


@dataclass(frozen=True)
class FitBundle:
    config: RunConfig
    fits: dict[date, LoadedFit]

    def serving_fit(self, day: date, fold: date, model_version_id: str) -> LoadedFit:
        fit = self.fits.get(fold)
        if fit is None or not fit.forecast_period.start <= day < fit.forecast_period.end_exclusive:
            raise ValueError(f"Fit {fold} did not serve delivery day {day}")
        if model_version_id not in (fit.record.model_version_id, fit.record.model_fingerprint):
            raise ValueError(f"Issued fit identity for delivery day {day} differs from published fit {fold}")
        return fit
