"""Replay the accepted price control and score the thermal experiment window."""

import argparse
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path

import numpy as np
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.scoring import metrics, paired_blocks
from forecasts.evaluation.workflow import evaluate
from forecasts.execution.run import _environment
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local
from forecasts.market import require_quarters
from forecasts.provenance import ROOT, digest


WARMUP_START = date(2026, 1, 1)
SCORE_START = date(2026, 2, 1)
END = date(2026, 10, 1)
METHODS = ("prices", "reference")


def main() -> None:
    """Regenerate the price and reference predictions, validate them, then score."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="Accepted run directory")
    parser.add_argument("--snapshot", type=Path, required=True, help="Pinned local snapshot")
    parser.add_argument("--output", type=Path, required=True, help="New evidence directory")
    args = parser.parse_args()

    receipt = json.loads((ROOT / "forecasts/reports/evaluation.json").read_text())
    archive = json.loads((args.archive / "manifest.json").read_text())
    config = RunConfig.from_dict(archive["config"])
    registered = RunConfig.from_dict(json.loads((ROOT / "forecasts/run-config.json").read_text()))
    if config != registered or config.evaluation_start != WARMUP_START or config.end_exclusive != END:
        raise ValueError("Archived settings differ from the registered evaluation")
    if archive["exploratory"] or any(
        archive[field] != receipt[field] for field in ("run_id", "mlflow_run_id", "code_revision")
    ):
        raise ValueError("Expected the accepted price run")
    if archive["artifacts"]["report.json"] != receipt["report_sha256"]:
        raise ValueError("Archived report differs from the accepted receipt")
    for name, expected in archive["artifacts"].items():
        if digest(args.archive / name) != expected:
            raise ValueError(f"Archived artifact checksum mismatch: {name}")
    environment = _environment()
    if environment != archive["environment"]:
        raise ValueError("Replay requires the accepted run's locked runtime")

    snapshot, tables = read_local(args.snapshot)
    if snapshot["snapshot_id"] != config.snapshot_id or config.snapshot_id != receipt["snapshot_id"]:
        raise ValueError("Replay requires the accepted frozen snapshot")

    args.output.mkdir(parents=True, exist_ok=False)
    evaluate(InputReader(tables), config, args.output, restore_models=args.archive / "models")
    predictions = pl.read_parquet(args.output / "predictions.parquet")
    expected = pl.read_parquet(args.archive / "predictions.parquet")
    parity = _verify_predictions(predictions, expected, config)

    scored = predictions.filter(pl.col("delivery_date") >= SCORE_START)
    dates = scored["delivery_date"].to_list()
    require_quarters(scored["delivery_utc"], SCORE_START, END, "Matched price-control grid")
    grouped = scored.with_columns(pl.col("delivery_date").dt.strftime("%Y-%m").alias("_month"))
    monthly = {
        month: _scores(rows, config)
        for (month,), rows in grouped.partition_by("_month", as_dict=True, maintain_order=True).items()
    }
    comparison = paired_blocks(scored["target"].to_numpy(), _quantiles(scored, config), dates, config.bootstrap)
    summary = {
        "accepted_run": {
            field: archive[field] for field in ("run_id", "mlflow_run_id", "metaflow_run_id", "code_revision")
        },
        "replay": {
            "method": "Current prices/calendar evaluation with archived CatBoost fits and recalibrated seasonal reference",
            "control_script_sha256": digest(Path(__file__)),
            "archived_manifest_sha256": digest(args.archive / "manifest.json"),
            "archived_lock_sha256": archive["lock_sha256"],
            "archived_predictions_sha256": archive["artifacts"]["predictions.parquet"],
            "replay_predictions_sha256": digest(args.output / "predictions.parquet"),
            "rows_verified": predictions.height,
            "max_absolute_differences": parity,
            "metadata_matches": True,
        },
        "snapshot_id": snapshot["snapshot_id"],
        "price_parquet_sha256": snapshot["files"]["prices"]["sha256"],
        "timing_limit": snapshot["timing_limits"]["prices"],
        "warmup": {"start": str(WARMUP_START), "end_exclusive": str(SCORE_START),
                   "rows": predictions.height - scored.height},
        "scoring": {"start": str(SCORE_START), "end_exclusive": str(END),
                    "rows": scored.height, "days": len(set(dates))},
        "bootstrap": asdict(config.bootstrap),
        "metrics": _scores(scored, config),
        "monthly": monthly,
        "comparison": comparison,
    }
    (args.output / "control-summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
    print(f"Verified {predictions.height} control rows and scored {scored.height} matched quarters.", flush=True)


def _verify_predictions(actual: pl.DataFrame, expected: pl.DataFrame, config: RunConfig) -> dict[str, float]:
    if actual.schema != expected.schema or actual.height != expected.height:
        raise ValueError("Reproduced prediction shape or schema differs from the archive")
    require_quarters(actual["delivery_utc"], WARMUP_START, END, "Price-control replay grid")
    differences = {}
    for name in actual.columns:
        if name == "target" or "_q" in name:
            replayed, archived = actual[name].to_numpy(), expected[name].to_numpy()
            np.testing.assert_allclose(replayed, archived, atol=config.tolerance.absolute,
                                       rtol=config.tolerance.relative, equal_nan=False, err_msg=name)
            differences[name] = float(np.max(np.abs(replayed - archived)))
        elif not actual[name].equals(expected[name]):
            raise ValueError(f"Reproduced metadata differs from the archive: {name}")
    return differences


def _scores(rows: pl.DataFrame, config: RunConfig) -> Report:
    targets = rows["target"].to_numpy()
    days = rows["delivery_date"].to_list()
    return {name: metrics(targets, values, days) for name, values in _quantiles(rows, config).items()}


def _quantiles(rows: pl.DataFrame, config: RunConfig) -> dict[str, np.ndarray]:
    return {name: rows.select(f"{name}_q{q}" for q in config.quantiles).to_numpy() for name in METHODS}


if __name__ == "__main__":
    main()
