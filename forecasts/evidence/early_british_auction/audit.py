"""Repeat the historical source-access audit that stopped the GB comparison before fitting."""
import argparse
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
from shutil import make_archive

import mlflow
import requests

from forecasts.market import cutoff, quarters
from .fx import DAY, END, START, fx_editions
from .tracking import execution

DECISION = date(2026, 2, 1)
EXCHANGE = "https://www.epexspot.com/en/market-results"
MIRROR = "https://agilerates.uk/api/agile_rates_region_C.json"
MODO = "https://api.modoenergy.com/pub/v1/gb/epex/day-ahead/hourly"


def audit(output: Path) -> None:
    """Record sample access failures, the required grid and an independent historical FX check."""
    with execution("GB hourly price · historical edition coverage") as run_id:
        output.mkdir(parents=True, exist_ok=False)
        sources = output / "responses"
        sources.mkdir()
        try:
            exchange = {}
            for day in (START, DECISION):
                response = probe(sources, f"epex-{day}", EXCHANGE, {
                    "market_area": "GB", "auction": "GB", "modality": "Auction", "sub_modality": "DayAhead",
                    "data_mode": "table", "trading_date": str(day - DAY), "delivery_date": str(day)})
                exchange[day] = response.status_code
            modo = probe(sources, "modo", MODO, {"date_from": str(DECISION), "date_to": str(DECISION)})
            mirror = probe(sources, "agile", MIRROR, {})
            mirror.raise_for_status()
            mirror_days = {date.fromisoformat(key) for key in mirror.json()["lastUpdate"]["sources"]["epexSpot"]["GB_GB"]}
            cdx = probe(sources, "wayback", "https://web.archive.org/cdx/search/cdx", {
                "url": MIRROR, "from": "20251014", "to": "20261002", "output": "json", "filter": "statuscode:200"})
            cdx.raise_for_status()
            if (set(exchange.values()) != {403} or modo.status_code != 403
                    or any(START <= day < END for day in mirror_days) or cdx.json()):
                raise RuntimeError("Auction source evidence changed. Inspect saved responses for recoverable editions.")

            fx = fx_editions(sources / "fx")
            ledger = output / "coverage.csv"
            with ledger.open("w", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(["delivery_day", "cutoff_utc", "phase", "quarters", "complete_gb_edition",
                                 "gb_evidence", "fx_fixing_day", "gbp_per_eur"])
                for day, (fixing, rate) in fx.items():
                    phase = "decision" if day >= DECISION else "warmup" if day.year == 2026 else "initial_training"
                    evidence = f"direct HTTP {exchange[day]}" if day in exchange else "no recovered edition in study archive"
                    writer.writerow([day, cutoff(day).isoformat(), phase, len(list(quarters(day, day + DAY))),
                                     False, evidence, fixing, rate])
            summary = {
                "run_id": run_id, "status": "FAILED", "stage": "pre-fit coverage",
                "required_start": str(START), "end_exclusive": str(END),
                "required_days": len(fx), "required_quarters": len(list(quarters(START, END))),
                "fx_fixings": len({fixing for fixing, _ in fx.values()}),
                "complete_auction_editions_in_run": 0, "scored_candidate_quarters": 0,
                "candidate_minus_prices_wis": None, "candidate_minus_reference_wis": None,
                "result": "No complete archive of hourly GB clearing prices paired to eligible edition evidence.",
                "limitations": "Two direct EPEX probes. Absence in this archive does not establish exchange delay.",
                "decision": "Keep baseline. Reopen with timestamped price editions covering training and scoring.",
            }
            (output / "conclusion.json").write_text(json.dumps(summary, indent=2) + "\n")
            for path in [ledger, output / "conclusion.json"]:
                mlflow.log_artifact(str(path), "research")
            mlflow.set_tag("mlflow.note.content", summary["result"] + " " + summary["decision"])
        finally:
            # Keep public-source responses private in local MLflow, including on failed attempts.
            bundle = make_archive(str(output / "source-responses"), "gztar", root_dir=sources)
            mlflow.log_artifact(bundle, "inputs")
        raise ValueError(f"Missing verified GB hourly edition archive for {START} through {END - DAY}; see research/coverage.csv")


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
    audit(parser.parse_args().output)
