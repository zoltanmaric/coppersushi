"""Replay the accepted models and score the registered development window."""
import argparse
from dataclasses import replace
from datetime import date
import json
from pathlib import Path

import numpy as np
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import forecast_months
from forecasts.evaluation.scoring import metrics, paired_blocks
from forecasts.evaluation.workflow import prepare_features
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local
from forecasts.market import require_quarters
from forecasts.provenance import digest

START = date(2026, 2, 1)
STOP = date(2026, 10, 1)
BASELINE = "4d647013a5414b35ad4fdc8db0175a33"


def main() -> None:
    """Check archived quantiles and outcomes on every quarter before scoring."""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "accepted_run", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.accepted_run / "manifest.json").read_text())
    config = RunConfig.from_dict(manifest["config"])
    snap_manifest, tables = read_local(args.snapshot)
    if manifest["mlflow_run_id"] != BASELINE or snap_manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Expected the registered price run and snapshot")
    for name, expected_hash in manifest["artifacts"].items():
        if name == "predictions.parquet" or name.startswith("models/"):
            if digest(args.accepted_run / name) != expected_hash:
                raise ValueError(f"Archived artifact checksum mismatch for {name}")
    reader = InputReader(tables)
    features = prepare_features(reader, config, args.output)
    config = replace(config, evaluation_start=START)
    replay = forecast_months(reader, features, config, args.output, args.accepted_run / "models")
    rows = replay.rows.sort("delivery_utc")
    require_quarters(rows["delivery_utc"], START, STOP, "Control replay")
    archived = (pl.read_parquet(args.accepted_run / "predictions.parquet")
                .filter(pl.col("delivery_date") >= START).sort("delivery_utc"))
    if not archived["delivery_utc"].equals(rows["delivery_utc"]):
        raise ValueError("Archive and replay delivery grids differ")
    names = ("prices", "reference")
    outputs = {name: rows.select([f"{name}_q{q}" for q in config.quantiles]).to_numpy()
               for name in names}
    for name, matrix in outputs.items():
        expected = archived.select([f"{name}_q{q}" for q in config.quantiles]).to_numpy()
        np.testing.assert_array_equal(matrix, expected)
    truth = reader.realized_prices()
    actual = np.array([truth[t] for t in rows["delivery_utc"]])
    np.testing.assert_array_equal(actual, archived["target"].to_numpy())
    days = rows["delivery_date"].to_list()
    monthly = {}
    for month in range(2, 10):
        keep = np.array([d.month == month for d in days])
        month_days = [d for d in days if d.month == month]
        monthly[f"2026-{month:02}"] = {n: metrics(actual[keep], q[keep], month_days)
                                      for n, q in outputs.items()}
    report = {"accepted_run": BASELINE, "exact_prediction_and_truth_parity": True,
              "pooled": {n: metrics(actual, q, days) for n, q in outputs.items()},
              "prices_minus_reference": paired_blocks(actual, outputs, days, config.bootstrap)["prices"],
              "monthly": monthly}
    rows.with_columns(pl.Series("target", actual)).write_parquet(args.output / "predictions.parquet")
    (args.output / "control.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
