"""Fetch SMARD price history for a specified Berlin date range."""
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from io import BytesIO
import json
from pathlib import Path
from typing import Annotated, Self
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, model_validator

from forecasts.inputs.input_config import PRICE_LAG_DAYS
from forecasts.inputs.sources import PAYLOADS, SourceArchive
from forecasts.market import BERLIN, quarters
from forecasts.inputs.input_types import PriceSeries, Report

SMARD = "https://www.smard.de/app/chart_data/4169/DE/"
RECEIPT = "retrieval.json"


def _parse_receipt_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("A retrieval timestamp must be ISO text with a UTC offset")
    return datetime.fromisoformat(value)


ReceiptTime = Annotated[AwareDatetime, BeforeValidator(_parse_receipt_time)]


class FileReceipt(BaseModel):
    """Time at which a downloaded member was received, with provider diagnostics."""
    model_config = ConfigDict(strict=True, extra="allow")
    retrieved_at_utc: ReceiptTime


class PriceArchiveReceipt(BaseModel):
    """An offset-aware acquisition timestamp and optional per-request receipts."""
    model_config = ConfigDict(strict=True, extra="forbid")
    retrieved_at_utc: ReceiptTime
    files: dict[str, FileReceipt] | None = None

    @model_validator(mode="after")
    def covers_members(self) -> Self:
        if self.files and any(member.retrieved_at_utc > self.retrieved_at_utc for member in self.files.values()):
            raise ValueError("Archive retrieval time precedes a member receipt")
        return self


def fetch_sources(root: Path, start: date, end: date) -> None:
    """Fetch the dated SMARD archive, aborting if a required request fails."""
    if start >= end:
        raise ValueError("Source collection requires a nonempty Berlin date range")
    (root / "inputs").mkdir(parents=True)
    _fetch_prices(root / PAYLOADS["prices"], start, end)


def required_lag_dates(delivery_date: date) -> tuple[date, ...]:
    """Return the Berlin delivery dates that supply this forecast's price features."""
    return tuple(delivery_date - timedelta(days=lag) for lag in PRICE_LAG_DAYS)


def require_coverage(start: date, end: date, prices: PriceSeries) -> None:
    """Require one price per Berlin delivery quarter, including clock changes."""
    if start >= end:
        raise ValueError("Source collection requires a nonempty Berlin date range")
    missing = [t for t in quarters(start, end) if prices.get(t) is None]
    if missing:
        raise ValueError(f"Missing {len(missing)} price quarters, first at {missing[0]}")


def price_archive_receipt(source: SourceArchive) -> Report:
    """Read the acquisition record from the exact bytes that supply the prices."""
    with ZipFile(BytesIO(source.payload)) as archive:
        receipt = json.loads(archive.read(RECEIPT))
    # Preserve the recorded timestamp spelling in the content-addressed provenance.
    PriceArchiveReceipt.model_validate(receipt)
    return receipt


def _fetch_prices(path: Path, start: date, end: date) -> None:
    raw, index_receipt = _fetch_smard("index_quarterhour.json", "quarter-hour index")
    try:
        available = set(json.loads(raw)["timestamps"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid SMARD quarter-hour index at {index_receipt['url']}: {exc}") from exc
    first = start - timedelta(days=start.weekday())
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
        archive.writestr("prices/index.json", raw)
        receipts = {"prices/index.json": index_receipt}
        for diff in range(0, (end - first).days, 7):
            week = first + timedelta(days=diff)
            moment = datetime.combine(week, datetime.min.time(), BERLIN)
            timestamp = int(moment.timestamp() * 1000)
            if timestamp not in available:
                raise ValueError(f"SMARD quarter-hour index omits week starting {week}")
            name = f"4169_DE_quarterhour_{timestamp}.json"
            data, receipt = _fetch_smard(name, f"Berlin week starting {week}")
            archive.writestr("prices/" + name, data)
            receipts["prices/" + name] = receipt
        _write_receipt(archive, receipts)


def _fetch_smard(filename: str, period: str) -> tuple[bytes, Report]:
    url = SMARD + filename
    try:
        payload, receipt = _fetch(Request(url))
        return payload, {**receipt, "url": url, "period": period}
    except (OSError, HTTPException) as exc:
        raise OSError(f"SMARD {period} request failed at {url}: {exc}") from exc


def _fetch(request: Request) -> tuple[bytes, Report]:
    with urlopen(request, timeout=45) as response:
        raw = response.read()
        return raw, {"url": request.full_url, "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                     "last_modified": response.headers.get("Last-Modified")}


def _write_receipt(archive: ZipFile, files: dict[str, Report]) -> None:
    archive.writestr(RECEIPT, json.dumps({"files": files, "retrieved_at_utc": max(
        record["retrieved_at_utc"] for record in files.values())}))
