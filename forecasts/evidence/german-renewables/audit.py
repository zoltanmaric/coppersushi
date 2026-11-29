"""Audit the retained 14.1.D country and control-area forecasts on the physical grid."""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from forecasts.market import BERLIN, cutoff, quarters

START = date(2025, 10, 14)  # Preceding day's edition for the first training lag.
STOP = date(2026, 10, 1)
PRODUCT = "GenerationForecastsForWindAndSolar_14.1.D_r3"
COUNTRY = "10Y1001A1001A83F"
AREAS = ("10YDE-VE-------2", "10YDE-RWENET---I", "10YDE-EON------1", "10YDE-ENBW-----N")
OFFSHORE = (AREAS[0], AREAS[2])
SOURCES = {"solar": "Solar", "onshore": "Wind Onshore", "offshore": "Wind Offshore"}
VALUE = "DayAheadGenerationForecast[MW]"


def main() -> None:
    """Write retained German rows and the timestamp-screened coverage for each quarter."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    index = pd.DatetimeIndex(list(quarters(START, STOP)), name="delivery_utc")
    dates = index.tz_convert(BERLIN).date
    screen = pd.DataFrame({"delivery_date": dates, "deadline": [cutoff(d) for d in dates]}, index=index)
    frames = []
    receipts = []
    for month in pd.period_range("2025-10", "2026-09", freq="M"):
        name = f"{month.strftime('%Y_%m')}_{PRODUCT}.csv"
        raw = args.archive / (name + ".zip")
        receipt = json.loads((args.archive / (name + ".json")).read_text())
        if (receipt["sha256"] != sha256(raw.read_bytes()).hexdigest()
                or receipt["request"]["filename"] != name):
            raise ValueError(f"Receipt mismatch for {name}")
        with ZipFile(raw) as archive, archive.open(name) as file:
            frame = pd.read_csv(file, sep="\t", low_memory=False)
        frames.append(frame[frame.AreaCode.isin((COUNTRY, *AREAS))].assign(source_file=name))
        receipts.append(receipt)
    rows = pd.concat(frames, ignore_index=True)
    rows["delivery_utc"] = pd.to_datetime(rows["DateTime(UTC)"], utc=True)
    rows = rows[rows.delivery_utc.isin(index)].copy()
    if not rows.ResolutionCode.eq("PT15M").all():
        raise ValueError("Unexpected resolution in German extract")
    rows["update_utc"] = pd.to_datetime(rows["UpdateTime(UTC)"], utc=True)
    rows = rows.merge(screen["deadline"], left_on="delivery_utc", right_index=True, validate="many_to_one")
    rows["eligible"] = np.isfinite(rows[VALUE]) & (rows.update_utc <= rows.deadline)
    rows.to_parquet(args.output / "retained.parquet", index=False)
    (args.output / "sources.json").write_text(json.dumps(receipts, indent=2) + "\n")
    wide = rows.pivot(index="delivery_utc", columns=["AreaCode", "ProductionType"], values="eligible")
    for short, fuel in SOURCES.items():
        areas = OFFSHORE if short == "offshore" else AREAS
        supplied = set(rows.loc[rows.ProductionType.eq(fuel), "AreaCode"])
        if supplied != {COUNTRY, *areas}:
            raise ValueError(f"Review contributing areas for {fuel}: {sorted(supplied)}")
        screen[short + "_country"] = wide[(COUNTRY, fuel)].reindex(index).eq(True)
        screen[short + "_areas"] = wide[[(a, fuel) for a in areas]].reindex(index).eq(True).all(axis=1)
    for route in ("country", "areas"):
        screen["wind_" + route] = screen["onshore_" + route] & screen["offshore_" + route]
    for feature in ("wind", "solar"):
        screen[feature] = screen[feature + "_country"] | screen[feature + "_areas"]
    screen.to_parquet(args.output / "quarters.parquet")
    daily = screen.groupby("delivery_date")[["wind_country", "wind_areas", "solar_country", "solar_areas",
                                             "wind", "solar"]].sum()
    daily.insert(0, "expected_quarters", screen.groupby("delivery_date").size())
    daily.to_csv(args.output / "daily.csv")


if __name__ == "__main__":
    main()
