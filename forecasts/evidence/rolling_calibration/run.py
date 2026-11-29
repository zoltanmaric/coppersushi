"""Replay the registered rolling interval experiment from the accepted forecast archive."""
import argparse
import hashlib
from datetime import date, timedelta
import json
from pathlib import Path
import subprocess

import mlflow
import numpy as np
import polars as pl

from forecasts.config import QUANTILES, RunConfig
from forecasts.evaluation.contracts import ScoredPredictions
from forecasts.evaluation.scoring import metrics, paired_blocks
from forecasts.execution import data_root
from forecasts.execution.review import Conclusion, publish
from forecasts.inputs.input_types import Report
from forecasts.inputs.selection import InputReader, PriceHistoryReader
from forecasts.inputs.snapshot import read_local
from forecasts.market import cutoff, require_quarters
from forecasts.model.contracts import FloatArray
from forecasts.provenance import ROOT, digest

PROPOSAL = "wiki/price-forecasting/research/interval-calibration.md"
PROPOSAL_SHA = "3345a86bc95578f014602d4dc68c97ee2f79021da618f30471c7602ae873ad0b"
FREEZE = "9acb8bd07a50128cc8d7e161967066e77f66d8e5"
PREDICTIONS_SHA = "122eace7e04dda750ad8d8bdd7dbc0d853c5e8b6e452898261df973a552e2b0b"
START = date(2026, 2, 1)
WINDOW = timedelta(days=28)
DAY = timedelta(days=1)


def main() -> None:
    """Read archived inputs and create a new MLflow execution in FORECAST_DATA_ROOT."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", type=Path, required=True,
                        help="Accepted forecast store with runs/, reproductions/ and loaded-snapshot/")
    args = parser.parse_args()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--", "forecasts", "pyproject.toml",
                                     "pixi.lock"], cwd=ROOT, text=True)
    if dirty:
        raise ValueError("Commit experiment code before starting a tracked execution")
    receipt = json.loads((ROOT / "forecasts/reports/evaluation.json").read_text())
    tracking = data_root() / "tracking"
    tracking.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{tracking / 'mlflow.db'}")
    name = "DE-LU rolling interval calibration"
    if mlflow.get_experiment_by_name(name) is None:
        mlflow.create_experiment(name, artifact_location=(tracking / "artifacts").as_uri())
    mlflow.set_experiment(name)
    with mlflow.start_run(run_name="28-day correction · February–September 2026") as run:
        run_id = run.info.run_id
        print(f"MLflow {run_id}", flush=True)
        # The wiki appends the outcome after this section. A shallow clone can still verify the freeze.
        proposal = (ROOT / PROPOSAL).read_text().partition("\n## Result\n")[0]
        if hashlib.sha256(proposal.encode()).hexdigest() != PROPOSAL_SHA:
            raise ValueError("Frozen proposal content differs from its registered digest")
        mlflow.log_text(proposal, "research/proposal.md")
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        mlflow.set_tags({"proposal_path": PROPOSAL, "proposal_revision": FREEZE, "code_revision": revision,
                         "baseline_mlflow_run": receipt["mlflow_run_id"]})
        try:
            execute(args.archive_root, receipt, run_id, revision)
        except Exception as error:
            mlflow.log_dict({"status": "failed", "error": str(error), "evaluation_start": START.isoformat(),
                             "end_exclusive": "2026-10-01"}, "research/failure.json")
            raise


def execute(archive: Path, receipt: Report, run_id: str, revision: str) -> None:
    """Check both controls, replay daily offsets, and attach the paired result to MLflow."""
    baseline = archive / "runs" / receipt["run_id"]
    replay = archive / "reproductions" / receipt["run_id"] / receipt["reproduction_attempt"] / "result"
    config = RunConfig.from_dict(json.loads((baseline / "config.json").read_text()))
    registered = RunConfig.from_dict(json.loads((ROOT / "forecasts/run-config.json").read_text()))
    if config != registered:
        raise ValueError("Archived forecast settings differ from the frozen comparison")
    for directory in (baseline, replay):
        if digest(directory / "predictions.parquet") != PREDICTIONS_SHA:
            raise ValueError(f"January–September control parity failed at {directory.name}")
    rows = ScoredPredictions.validate(pl.read_parquet(replay / "predictions.parquet").sort("delivery_utc"))
    require_quarters(rows["delivery_utc"], config.evaluation_start, config.end_exclusive, "Control forecasts")
    for artifact in ("config.json", "manifest.json"):
        mlflow.log_artifact(str(baseline / artifact), artifact_path="baseline")
    mlflow.log_artifact(str(replay / "verification.json"), artifact_path="baseline")
    mlflow.log_artifact(str(ROOT / "pixi.lock"), artifact_path="environment")
    mlflow.log_artifact(str(ROOT / "pyproject.toml"), artifact_path="environment")
    mlflow.log_params({"window_days": WINDOW.days, "predictions_sha256": PREDICTIONS_SHA,
                       "bootstrap_seed": config.bootstrap.seed, "bootstrap_samples": config.bootstrap.samples,
                       "bootstrap_block_days": config.bootstrap.block_days})
    evaluation = rows.filter(pl.col("delivery_date") >= START)
    controls = {name: _quantiles(evaluation, name) for name in ("prices", "reference")}
    truth = evaluation["target"].to_numpy()
    days = evaluation["delivery_date"].to_list()
    report: Report = {"methods": {name: _summarize(truth, quantiles, days) for name, quantiles in controls.items()},
              "paired_wis": paired_blocks(truth, controls, days, config.bootstrap)}
    mlflow.log_dict(report, "controls/report.json")

    snapshot = archive / "loaded-snapshot"
    manifest, tables = read_local(snapshot)
    if manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Incorrect price snapshot for February–September calibration")
    mlflow.log_artifact(str(snapshot / "manifest.json"), artifact_path="inputs")
    reader = InputReader(tables)
    history = rows.select("delivery_utc", "delivery_date", *[f"prices_q{q}" for q in QUANTILES])
    forecasts = []
    offsets = []
    for (day,), group in evaluation.partition_by("delivery_date", as_dict=True, maintain_order=True).items():
        if day.day == 1:
            print(f"Calibrating {day:%Y-%m}", flush=True)
        offset = daily_offsets(reader, history, day)
        offsets.append({"delivery_date": day.isoformat(), "issue_utc": cutoff(day).isoformat(),
                        "offsets": offset.tolist()})
        forecasts.append(correct_bounds(_quantiles(group, "prices"), offset))
    calibrated = np.concatenate(forecasts)
    if not np.array_equal(calibrated[:, 2], controls["prices"][:, 2]):
        raise ValueError("Calibration moved the median")
    report["methods"]["calibrated"] = _summarize(truth, calibrated, days)
    paired = {f"calibrated_minus_{name}": paired_blocks(
        truth, {"calibrated": calibrated, "reference": control}, days, config.bootstrap)["calibrated"]
        for name, control in controls.items()}
    report["paired_wis"] = {"prices_minus_reference": report["paired_wis"]["prices"], **paired}
    advance = paired["calibrated_minus_prices"]["ci_95"][1] < 0
    effect = paired["calibrated_minus_prices"]
    conclusion: Conclusion = {"result": f"Paired WIS difference vs CatBoost {effect['wis_difference']:.3f} €/MWh, 95% interval {effect['ci_95']}.",
                  "decision": "Advance to fresh-date confirmation" if advance else "Retain control",
                  "limitations": "Development dates; historical SMARD timing assumed.",
                  "evidence_artifacts": [f"runs:/{run_id}/results/report.json"]}
    output = data_root() / "runs" / run_id
    output.mkdir(parents=True, exist_ok=False)
    results = evaluation.select("delivery_utc", "delivery_date", "target",
                                *[f"{name}_q{q}" for name in controls for q in QUANTILES])
    results.with_columns([pl.Series(f"calibrated_q{q}", calibrated[:, i]) for i, q in enumerate(QUANTILES)]
                         ).write_parquet(output / "predictions.parquet")
    mlflow.log_artifact(str(output / "predictions.parquet"), artifact_path="results")
    mlflow.log_dict({"quantiles": list(QUANTILES), "days": offsets}, "results/offsets.json")
    mlflow.log_metrics({f"{name}_wis": values["overall"]["wis"] for name, values in report["methods"].items()})
    result = {"run_id": run_id, "code_revision": revision, "baseline_run": receipt["run_id"],
              "snapshot_id": config.snapshot_id, "control_predictions_sha256": PREDICTIONS_SHA,
              "scored_predictions_sha256": digest(output / "predictions.parquet"),
              "proposal_revision": FREEZE, "proposal_sha256": PROPOSAL_SHA,
              "decision": conclusion["decision"], **report}
    (output / "report.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    mlflow.log_artifact(str(output / "report.json"), artifact_path="results")
    publish(run_id, conclusion, "research/conclusion.json")


def daily_offsets(reader: PriceHistoryReader, forecasts: pl.DataFrame, day: date) -> FloatArray:
    """Calculate offsets from earlier forecasts and labels eligible at this issue."""
    start = day - WINDOW
    eligible = reader.price_history(day, cutoff(day), earliest_day=start)
    past = forecasts.filter(pl.col("delivery_date").is_between(start, day, closed="left"))
    window = past.join(eligible, left_on="delivery_utc", right_on="valid_utc", how="inner").drop_nulls(
        subset=["price_eur_mwh"])
    require_quarters(window["delivery_utc"], start, day, f"Calibration labels and forecasts for {day}")
    errors = window["price_eur_mwh"].to_numpy()[:, None] - _quantiles(window, "prices")
    return np.array([0.0 if q == 0.5 else np.quantile(errors[:, i], q, method="linear")
                     for i, q in enumerate(QUANTILES)])


def correct_bounds(predictions: FloatArray, offsets: FloatArray) -> FloatArray:
    """Nest each corrected pair around the unchanged median."""
    result = predictions + offsets
    result[:, 1] = np.minimum(result[:, 1], result[:, 2])
    result[:, 3] = np.maximum(result[:, 3], result[:, 2])
    result[:, 0] = np.minimum(result[:, 0], result[:, 1])
    result[:, 4] = np.maximum(result[:, 4], result[:, 3])
    return result


def _quantiles(rows: pl.DataFrame, method: str) -> FloatArray:
    return rows.select([f"{method}_q{q}" for q in QUANTILES]).to_numpy()


def _summarize(truth: FloatArray, forecasts: FloatArray, days: list[date]) -> Report:
    months = np.array([day.strftime("%Y-%m") for day in days])
    monthly = {}
    for month in np.unique(months):
        keep = months == month
        monthly[str(month)] = metrics(truth[keep], forecasts[keep], np.array(days)[keep].tolist())
    return {"overall": metrics(truth, forecasts, days), "monthly": monthly}


if __name__ == "__main__":
    main()
