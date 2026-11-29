"""Repeat the historical source-access audit that stopped the GB comparison before fitting."""
import argparse
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
from shutil import copytree, ignore_patterns, make_archive

import mlflow
import requests

from forecasts.market import cutoff, quarters
from .editions import read_edition
from .fx import DAY, END, START, fx_editions
from .tracking import execution

DECISION = date(2026, 2, 1)
EXCHANGE = "https://www.epexspot.com/en/market-results"
MIRROR = "https://agilerates.uk/api/agile_rates_region_C.json"
MODO = "https://api.modoenergy.com/pub/v1/gb/epex/day-ahead/hourly"


def audit(output: Path, rendered: Path, captured: Path | None) -> None:
    """Audit retained auction tables against every required quarter and preserve the gaps."""
    with execution("GB hourly price · historical edition coverage") as run_id:
        output.mkdir(parents=True, exist_ok=False)
        sources = output / "responses"
        if captured is None:
            sources.mkdir()
        else:
            copytree(captured, sources, ignore=ignore_patterns("rendered"))
        try:
            if captured is None:
                collect_probes(sources)
            copytree(rendered, sources / "rendered")
            fx = fx_editions(sources / "fx")
            editions = {}
            for path in sorted((sources / "rendered").glob("*.json")):
                edition = read_edition(path)
                if edition.day in editions or edition.day not in fx:
                    raise ValueError(f"Duplicate or unregistered edition for {edition.day}")
                editions[edition.day] = edition
            ledger = output / "coverage.csv"
            features = output / "gb-quarters.csv"
            with ledger.open("w", newline="") as file, features.open("w", newline="") as values:
                writer, rows = csv.writer(file), csv.writer(values)
                writer.writerow(["delivery_day", "cutoff_utc", "phase", "quarters", "complete_gb_edition",
                                 "gb_evidence", "fx_fixing_day", "gbp_per_eur"])
                rows.writerow(["delivery_utc", "published_utc", "edition_sha256", "gbp_per_mwh", "fx_fixing_day",
                               "gbp_per_eur", "eur_per_mwh"])
                for day, (fixing, rate) in fx.items():
                    phase = "decision" if day >= DECISION else "warmup" if day.year == 2026 else "initial_training"
                    grid = list(quarters(day, day + DAY))
                    if day in editions:
                        edition = editions[day]
                        evidence = edition.source_sha256
                        for i, ts in enumerate(grid):
                            price = edition.gbp_per_mwh[i // 4]
                            rows.writerow([ts.isoformat(), edition.published.isoformat(), evidence, price, fixing,
                                           rate, price / rate])
                    else:
                        evidence = "No recovered GB hourly edition with eligible publication evidence"
                        receipt = sources / f"epex-{day}.json"
                        if receipt.exists():
                            evidence += f"; direct HTTP {json.loads(receipt.read_bytes())['status']}"
                    writer.writerow([day, cutoff(day).isoformat(), phase, len(grid), day in editions, evidence,
                                     fixing, rate])
            missing = sorted(fx.keys() - editions.keys())
            quarter_count = len(list(quarters(START, END)))
            recovered = sum(len(e.gbp_per_mwh) * 4 for e in editions.values())
            result = f"Recovered eligible GB editions for {len(editions)}/{len(fx)} required days."
            conclusion = {
                "run_id": run_id, "status": "FAILED" if missing else "PASSED", "stage": "pre-fit coverage",
                "required_start": str(START), "end_exclusive": str(END),
                "required_days": len(fx), "required_quarters": quarter_count,
                "fx_fixings": len({fixing for fixing, _ in fx.values()}),
                "complete_auction_editions_in_run": len(editions), "recovered_quarters": recovered,
                "missing_days": len(missing), "missing_quarters": quarter_count - recovered,
                "scored_candidate_quarters": 0, "candidate_minus_prices_wis": None,
                "candidate_minus_reference_wis": None, "result": result,
                "limitations": "Two direct EPEX probes. Missing editions in this inventory do not establish late publication.",
                "decision": "Keep baseline until training and scoring coverage is complete." if missing else "Proceed to fitting.",
            }
            (output / "conclusion.json").write_text(json.dumps(conclusion, indent=2) + "\n")
            mlflow.log_artifact(str(features), "inputs")
            for path in [ledger, output / "conclusion.json"]:
                mlflow.log_artifact(str(path), "research")
            mlflow.set_tag("mlflow.note.content", result + " See research/coverage.csv for affected days.")
        finally:
            bundle = make_archive(str(output / "source-responses"), "gztar", root_dir=sources)
            mlflow.log_artifact(bundle, "inputs")
        if missing:
            raise ValueError(f"Missing eligible GB curves on {len(missing)} days, first {missing[0]}; see research/coverage.csv")


def collect_probes(sources: Path) -> None:
    """Capture exchange, reseller, rolling mirror and historical mirror access evidence."""
    for day in (START, DECISION):
        probe(sources, f"epex-{day}", EXCHANGE, {
            "market_area": "GB", "auction": "GB", "modality": "Auction", "sub_modality": "DayAhead",
            "data_mode": "table", "trading_date": str(day - DAY), "delivery_date": str(day)})
    probe(sources, "modo", MODO, {"date_from": str(DECISION), "date_to": str(DECISION)})
    probe(sources, "agile", MIRROR, {})
    probe(sources, "wayback", "https://web.archive.org/cdx/search/cdx", {
        "url": MIRROR, "from": "20251014", "to": "20261002", "output": "json", "filter": "statuscode:200"})


def probe(directory: Path, name: str, url: str, params: dict[str, str]) -> requests.Response:
    """Capture the response at the source boundary, before checking its status or payload."""
    response = requests.get(url, params=params, timeout=20)
    (directory / f"{name}.body").write_bytes(response.content)
    (directory / f"{name}.json").write_text(json.dumps({
        "url": response.url, "status": response.status_code,
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "source_date_header": response.headers.get("Date"), "content_type": response.headers.get("Content-Type"),
    }))
    return response


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("rendered", type=Path, help="Retained EPEX table captures, one JSON file per page")
    parser.add_argument("--captured", type=Path, help="Replay previously collected HTTP and ECB responses")
    args = parser.parse_args()
    audit(args.output, args.rendered, args.captured)
