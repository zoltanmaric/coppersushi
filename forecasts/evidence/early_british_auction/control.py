"""Regenerate the accepted forecasts and score the frozen decision window."""
import argparse
from dataclasses import replace
from datetime import date
import json
from pathlib import Path

import mlflow
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.workflow import evaluate
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import read_local
from forecasts.provenance import ROOT, digest
from .tracking import execution


def control(archive: Path, snapshot: Path, output: Path) -> None:
    """Restore accepted fits and require identical predictions and truth before reporting scores."""
    with execution("Control · accepted monthly fits vs seasonal reference") as run_id:
        receipt = json.loads((ROOT / "forecasts/reports/evaluation.json").read_bytes())
        source = json.loads((archive / "manifest.json").read_bytes())
        if source["mlflow_run_id"] != receipt["mlflow_run_id"] or digest(archive / "report.json") != receipt["report_sha256"]:
            raise ValueError("Archive does not match the accepted run receipt")
        for name, expected in source["artifacts"].items():
            if digest(archive / name) != expected:
                raise ValueError(f"Accepted artifact changed: {name}")
        config = RunConfig.from_dict(json.loads((ROOT / "forecasts/run-config.json").read_bytes()))
        if config != RunConfig.from_dict(source["config"]):
            raise ValueError("Accepted and registered forecast settings differ")
        manifest, tables = read_local(snapshot)
        if manifest["snapshot_id"] != config.snapshot_id:
            raise ValueError("Snapshot does not match the accepted run")
        mlflow.log_artifact(str(archive / "manifest.json"), "baseline")
        mlflow.log_artifact(str(snapshot / "manifest.json"), "snapshot")
        config = replace(config, evaluation_start=date(2026, 2, 1))
        output.mkdir(parents=True, exist_ok=False)
        report = evaluate(InputReader(tables), config, output, restore_models=archive / "models")
        archived = pl.read_parquet(archive / "predictions.parquet").filter(pl.col("delivery_date") >= config.evaluation_start)
        replay = pl.read_parquet(output / "predictions.parquet")
        if not replay.equals(archived):
            raise ValueError("Control replay differs from archived evaluation rows")
        conclusion = {"run_id": run_id, "baseline_mlflow_run_id": source["mlflow_run_id"],
                      "identical_rows": len(replay), "predictions_sha256": digest(output / "predictions.parquet"),
                      "metrics": report["metrics"], "paired_prices_minus_reference": report["comparison"]["prices"],
                      "by_month": report["breakdowns"]["month"], "decision": "Retain as control",
                      "limitations": "Inspected development dates; frozen German price timing is assumed."}
        (output / "control.json").write_text(json.dumps(conclusion, indent=2) + "\n")
        mlflow.log_artifact(str(output / "control.json"), "research")
        mlflow.log_artifact(str(output / "predictions.parquet"))
        mlflow.log_artifact(str(output / "report.json"))
        mlflow.log_metrics({f"{method}.wis": scores["wis"] for method, scores in report["metrics"].items()})
        mlflow.set_tag("mlflow.note.content", f"Identical to accepted archive on all {len(replay)} decision quarters. See research/control.json.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("archive", "snapshot", "output"):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    control(args.archive, args.snapshot, args.output)
