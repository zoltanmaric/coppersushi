"""Read four dated MaStR combustion-unit exports and ENTSO-E's annual German fleet table."""

import argparse
import csv
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from hashlib import file_digest
import json
import re
from pathlib import Path
from xml.etree import ElementTree


# MaStR catalogue 133 (Energietraeger), status catalogue 4 and country catalogue 6.
FUELS = {"2407": "hard coal", "2408": "lignite", "2410": "gas"}
GERMANY = "10Y1001A1001A83F"
MONTHS = ("20251001_25.1", "20260101_25.2", "20260401_25.2", "20260701_26.1")
FMS_FLEET = "InstalledGenerationCapacityAggregated_14.1.A_r3.csv"


def main() -> None:
    """Write fleet edition identities, country MW and the Mannheim allocation check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Directory of fleet CSV and dated XML members")
    args = parser.parse_args()
    annual = args.input / FMS_FLEET
    with annual.open(encoding="utf-8-sig") as stream:
        rows = [
            row for row in csv.DictReader(stream, delimiter="\t")
            if row["AreaCode"] == GERMANY and row["Year"] in {"2025", "2026"}
            and row["ProductionType"] in {"Fossil Gas", "Fossil Hard coal", "Fossil Brown coal/Lignite"}
        ]
    if len({(r["Year"], r["ProductionType"]) for r in rows}) != 6 or len(rows) != 6:
        raise ValueError("Expected an annual German-country row for each fuel in 2025 and 2026")
    print(json.dumps({
        "entsoe_country": {"filename": annual.name, "sha256": _sha256(annual), "rows": rows},
        "mastr": [_quarter(args.input, edition) for edition in MONTHS],
    }, indent=2))


def _quarter(directory: Path, edition: str) -> dict:
    path = directory / f"{edition}-EinheitenVerbrennung.xml"
    url = f"https://download.marktstammdatenregister.de/Stichtag/Gesamtdatenexport_{edition}.zip"
    catalogue = (directory / "mastr.html").read_text()
    entry = catalogue.split(f'href="{url}"', 1)[1].split('<h4', 1)[0]
    updated = re.search(r"Letzte Aktualisierung: (\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2})", entry)
    if updated is None:
        raise ValueError(f"Catalogue update date absent for {edition}")
    receipt = json.loads((directory / f"{edition}-receipt.json").read_text())
    as_of = date.fromisoformat(edition[:8])
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    counts: Counter[str] = Counter()
    mannheim = []
    for _, unit in ElementTree.iterparse(path, events=["end"]):
        if unit.tag != "EinheitVerbrennung":
            continue
        fuel = FUELS.get(unit.findtext("Energietraeger", ""))
        if fuel and unit.findtext("Land") == "84" and unit.findtext("EinheitBetriebsstatus") == "35":
            if date.fromisoformat(unit.findtext("DatumLetzteAktualisierung")[:10]) > as_of:
                raise ValueError(f"Unit updated after nominal snapshot date in {path.name}")
            mw = Decimal(unit.findtext("Nettonennleistung")) / 1000
            totals[fuel] += mw
            counts[fuel] += 1
            if unit.findtext("NameKraftwerk") == "Grosskraftwerk Mannheim":
                mannheim.append({"unit": unit.findtext("NameStromerzeugungseinheit"),
                                 "eic": unit.findtext("Weic"), "net_mw": float(mw)})
        unit.clear()
    if set(totals) != set(FUELS.values()):
        raise ValueError(f"Missing fuel in {path.name}")
    return {
        "source": url, "catalogue_last_update_as_displayed": updated.group(1),
        "download_http_last_modified": receipt["last_modified"], "retrieved_utc": receipt["retrieved"],
        "member": "EinheitenVerbrennung.xml", "sha256": _sha256(path), "edition": str(as_of),
        "german_in_service_units": counts, "net_mw": {f: float(v) for f, v in totals.items()},
        "mannheim_blocks": sorted(mannheim, key=lambda row: row["unit"]),
    }


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


if __name__ == "__main__":
    main()
