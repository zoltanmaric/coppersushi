"""Read retained, rendered EPEX tables whose query parameters can name a different auction."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import re
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel

from forecasts.market import BERLIN, cutoff, quarters
from forecasts.provenance import digest
from .fx import DAY


class RenderedPage(BaseModel):
    url: str
    retrieved_utc: AwareDatetime
    text: str


@dataclass(frozen=True)
class Edition:
    day: date
    published: datetime
    source_sha256: str
    gbp_per_mwh: tuple[Decimal, ...]


def read_edition(path: Path) -> Edition:
    """Read the rendered auction identity, source update, physical hours and GBP prices."""
    page = RenderedPage.model_validate_json(path.read_bytes())
    url = urlsplit(page.url)
    if (url.scheme, url.hostname, url.path) != ("https", "www.epexspot.com", "/en/market-results"):
        raise ValueError(f"Unexpected EPEX source in {path.name}")
    header = re.match(r"## Auction > Day-Ahead > GB DAA 1 \(60'\) > GB > ([^\n]+)\n", page.text)
    stamp = re.search(r"^Last update: (.+) \(([\d:]+) CET/CEST\)$", page.text, re.M)
    if header is None or stamp is None:
        raise ValueError(f"Missing auction identity or dated update in {path.name}")
    day = datetime.strptime(header[1], "%d %B %Y").date()
    published = datetime.strptime(" ".join(stamp.groups()), "%d %B %Y %H:%M:%S").replace(tzinfo=BERLIN)
    if published.date() != day - DAY or published >= cutoff(day) or published > page.retrieved_utc:
        raise ValueError(f"Ineligible GB update {published} for {day}")

    hours = list(quarters(day, day + DAY))[::4]
    expected = [f"{ts.astimezone(BERLIN).hour:02d} - {ts.astimezone(BERLIN).hour + 1:02d}" for ts in hours]
    labels = re.findall(r"^  \* (.+)$", page.text, re.M)
    # These recovered tables have ordinary days. Ambiguous clock-change labels need separate evidence.
    if labels != expected or len(set(labels)) != len(labels):
        raise ValueError(f"Unverified hourly delivery mapping for {day}")
    _, marker, table = page.text.partition("(£/MWh)\n--- | --- | --- | ---\n")
    rows = [line.split("  | ") for line in table.strip().splitlines()]
    if not marker or len(rows) != len(hours) or any(len(row) != 4 for row in rows):
        raise ValueError(f"Incomplete GBP/MWh table for {day}")
    prices = tuple(Decimal(row[-1].strip()) for row in rows)
    if not all(price.is_finite() for price in prices):
        raise ValueError(f"Non-finite price for {day}")
    return Edition(day, published.astimezone(timezone.utc), digest(path), prices)
