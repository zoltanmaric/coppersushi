"""Identify the frozen physical inputs and the delivery grid that requires member forecasts."""
from argparse import ArgumentParser
from datetime import date, timedelta
import json
from pathlib import Path

import polars as pl

from forecasts.config import RunConfig
from forecasts.inputs.snapshot import read_local
from forecasts.market import quarters
from forecasts.provenance import ROOT


def main() -> None:
    """Print the verified snapshot inventory and the expected size of each audit period."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    args = parser.parse_args()
    config = RunConfig.from_dict(json.loads((ROOT / "forecasts/run-config.json").read_text()))
    manifest, tables = read_local(args.snapshot)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Source audit requires the registered snapshot")
    weather = pl.from_arrow(tables["weather"])
    units = weather.select("variable", "unit").unique().sort("variable")
    score_start = date(2026, 2, 1)
    periods = [
        ("initial_training", config.train_start, config.evaluation_start),
        ("warmup", config.evaluation_start, score_start),
        ("scoring", score_start, config.end_exclusive),
    ]
    print(json.dumps({
        "snapshot_id": config.snapshot_id,
        "tables": {name: {"rows": table.num_rows, "columns": table.column_names,
                          "sha256": manifest["files"][name]["sha256"]} for name, table in tables.items()},
        "weather_models": sorted(weather["model"].unique()),
        "weather_variables": units.to_dicts(),
        "weather_locations": weather["location"].n_unique(),
        "demand_area_codes": sorted(tables["demand"]["area_code"].unique().to_pylist()),
        "required_periods": {name: {
            "first_delivery_day": start.isoformat(), "last_delivery_day": (stop - timedelta(days=1)).isoformat(),
            "days": (stop - start).days, "quarters": sum(1 for _ in quarters(start, stop)),
        } for name, start, stop in periods},
    }, indent=2))


if __name__ == "__main__":
    main()
