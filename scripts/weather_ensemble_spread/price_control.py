"""Refit the independent price control, verify the accepted grid, and score February–September."""
from argparse import ArgumentParser
from dataclasses import asdict, replace
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from typing import cast

import numpy as np
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import forecast_months
from forecasts.evaluation.contracts import FORECAST_METHODS, BacktestPredictions, Predictions
from forecasts.evaluation.workflow import prepare_features, score_predictions
from forecasts.execution.run import _environment, prepare
from forecasts.execution.tracking import record_execution, tracking_client
from forecasts.inputs.input_types import PriceSeries, Report
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import canonical, read_local
from forecasts.market import BERLIN, require_quarters
from forecasts.provenance import ROOT, digest


PROPOSAL = "wiki/price-forecasting/research/weather-ensemble-spread.md"
PROPOSAL_REVISION = "0a18178c829eea487a8eafa76a1dcb1367d90ed9"
ACCEPTED_ID = "df111a196c10416aa61d2a15"
ACCEPTED_PREDICTIONS_SHA256 = "122eace7e04dda750ad8d8bdd7dbc0d853c5e8b6e452898261df973a552e2b0b"
SCORE_START = date(2026, 2, 1)


def main() -> None:
    """Run from the repository checkout with the frozen script committed."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--accepted-run", type=Path, required=True)
    args = parser.parse_args()
    directory, config = prepare(ROOT / "forecasts/run-config.json", proposal=ROOT / PROPOSAL)
    manifest = _freeze(directory, config)
    client = tracking_client()
    with record_execution(directory, config) as run_id:
        print(f"Price control forecast run {directory.name}, MLflow {run_id}", flush=True)
        client.set_tag(run_id, "mlflow.runName", "Weather ensemble spread · independent price control")
        client.set_tag(run_id, "execution_role", "weather_ensemble_spread_price_control")
        client.log_param(run_id, "score_start", SCORE_START.isoformat())
        try:
            (directory / "snapshot-manifest.json").write_bytes((args.snapshot / "manifest.json").read_bytes())
            for name in ("config.json", "pixi.lock", "pyproject.toml", "snapshot-manifest.json"):
                client.log_artifact(run_id, str(directory / name), "start")
            receipt = _run(config, args.snapshot, args.accepted_run, directory)
            receipt.update(forecast_run_id=directory.name, mlflow_run_id=run_id,
                           code_revision=manifest["code_revision"], proposal=manifest["proposal"])
            (directory / "price-control.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n")
            for method, scores in receipt["metrics"].items():
                for key, value in scores.items():
                    client.log_metric(run_id, f"{method}.{key}", value)
            conclusion = {
                "result": f"The independent refit verified all archived quarters and scored {receipt['scored_quarters']} "
                          f"quarters. CatBoost WIS was {receipt['metrics']['prices']['wis']:.4f} EUR/MWh. "
                          f"Seasonal reference WIS was {receipt['metrics']['reference']['wis']:.4f} EUR/MWh.",
                "limitations": ["Historical price availability is assumed.", "The scoring dates were previously inspected."],
                "decision": "Retain the verified price control for comparison with a fully covered weather experiment.",
                "evidence_artifacts": ["run/price-control.json", "run/predictions.parquet"],
            }
            client.log_dict(run_id, conclusion, "research/conclusion.json")
            client.set_tag(run_id, "mlflow.note.content", conclusion["result"])
        except Exception as error:
            client.log_dict(run_id, {"type": type(error).__name__, "message": str(error)}, "run/failure.json")
            raise
        finally:
            manifest.update(mlflow_run_id=run_id, artifacts={
                path.relative_to(directory).as_posix(): digest(path)
                for path in sorted(directory.rglob("*")) if path.is_file() and path.name != "manifest.json"
            })
            (directory / "manifest.json").write_bytes(canonical(manifest))
            client.log_artifacts(run_id, str(directory), "run")


def _freeze(directory: Path, config: RunConfig) -> Report:
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    # The proposal at HEAD may now include the result. Retain the pre-score document.
    proposal = _git("show", f"{PROPOSAL_REVISION}:{PROPOSAL}")
    (directory / "proposal.md").write_bytes(proposal)
    manifest["proposal"].update(git_revision=PROPOSAL_REVISION, sha256=sha256(proposal).hexdigest())
    manifest.update(
        environment=_environment(), snapshot_id=config.snapshot_id,
        control={"prediction_start": config.evaluation_start.isoformat(), "score_start": SCORE_START.isoformat(),
                 "end_exclusive": config.end_exclusive.isoformat(), "fit_mode": "fresh_monthly_refits"},
        accepted_run={"id": ACCEPTED_ID, "predictions_sha256": ACCEPTED_PREDICTIONS_SHA256},
    )
    fingerprint_fields = {key: value for key, value in manifest.items() if key not in {"run_id", "experiment_fingerprint"}}
    manifest["experiment_fingerprint"] = sha256(canonical(fingerprint_fields)).hexdigest()
    path.write_bytes(canonical(manifest))
    return manifest


def _run(config: RunConfig, snapshot: Path, accepted: Path, directory: Path) -> Report:
    accepted_manifest = json.loads((accepted / "manifest.json").read_text())
    archived = accepted / "predictions.parquet"
    if (accepted_manifest["run_id"] != ACCEPTED_ID
            or accepted_manifest["artifacts"]["predictions.parquet"] != ACCEPTED_PREDICTIONS_SHA256
            or digest(archived) != ACCEPTED_PREDICTIONS_SHA256):
        raise ValueError(f"Accepted prediction checksum mismatch for {ACCEPTED_ID}")
    if RunConfig.from_dict(accepted_manifest["config"]) != config:
        raise ValueError(f"Control settings differ from accepted run {ACCEPTED_ID}")
    snapshot_manifest, tables = read_local(snapshot)
    if snapshot_manifest["snapshot_id"] != config.snapshot_id:
        raise ValueError("Control requires the registered frozen price snapshot")
    print("Snapshot and accepted prediction checksums verified", flush=True)
    reader = InputReader(tables)
    features = prepare_features(reader, config, directory)
    forecasts = forecast_months(reader, features, config, directory)
    forecasts.rows.write_parquet(directory / "warmup-and-evaluation-forecasts.parquet")
    parity = _parity(forecasts, reader.realized_prices(), pl.read_parquet(archived), config)
    print("Verified full January–September grid, ten quantiles and realised truth", flush=True)
    rows = cast(DataFrame[Predictions], forecasts.rows.filter(pl.col("delivery_date") >= SCORE_START))
    raw = rows.select([f"{config.model_method}_raw_q{q}" for q in config.quantiles]).to_numpy()
    scored = replace(forecasts, rows=rows,
                     crossing_rows={config.model_method: int(np.any(np.diff(raw, axis=1) < 0, axis=1).sum())})
    report = score_predictions(scored, reader, replace(config, evaluation_start=SCORE_START), directory)
    return {
        "source": {"snapshot_id": config.snapshot_id, "prices_sha256": snapshot_manifest["files"]["prices"]["sha256"],
                   "accepted_run": ACCEPTED_ID, "accepted_predictions_sha256": ACCEPTED_PREDICTIONS_SHA256},
        "fit": {"mode": "fresh_monthly_refits", "months": len(forecasts.folds)},
        "parity": parity,
        "score_start": SCORE_START.isoformat(), "score_end_exclusive": config.end_exclusive.isoformat(),
        "scored_quarters": report["scored_rows"], "bootstrap": asdict(config.bootstrap),
        "metrics": report["metrics"], "monthly": report["breakdowns"]["month"],
        "paired_wis_eur_mwh": report["comparison"],
    }


def _parity(forecasts: BacktestPredictions, truth: PriceSeries, archived: pl.DataFrame, config: RunConfig) -> Report:
    current = forecasts.rows.sort("delivery_utc")
    expected = archived.sort("delivery_utc")
    start, end = config.evaluation_start, config.end_exclusive
    for label, frame in (("refit", current), ("accepted run", expected)):
        timestamps = frame["delivery_utc"].to_list()
        require_quarters(timestamps, start, end, label)
        if frame["delivery_date"].to_list() != [timestamp.astimezone(BERLIN).date() for timestamp in timestamps]:
            raise ValueError(f"Berlin delivery dates differ from UTC grid for {label} ({start} to {end}, exclusive)")
    realised = [truth.get(timestamp) for timestamp in current["delivery_utc"].to_list()]
    if any(value is None or not np.isfinite(value) for value in realised):
        missing = [timestamp for timestamp, value in zip(current["delivery_utc"], realised)
                   if value is None or not np.isfinite(value)]
        raise ValueError(f"{len(missing)} invalid realised prices, first at {missing[0].isoformat()}")
    np.testing.assert_array_equal(realised, expected["target"].to_numpy(), err_msg="Full-grid realised price parity")
    differences = {}
    for method in FORECAST_METHODS:
        for quantile in config.quantiles:
            column = f"{method}_q{quantile}"
            values, baseline = current[column].to_numpy(), expected[column].to_numpy()
            np.testing.assert_allclose(values, baseline, atol=config.tolerance.absolute,
                                       rtol=config.tolerance.relative, equal_nan=False, err_msg=column)
            differences[column] = float(np.max(np.abs(values - baseline)))
    return {"start": start.isoformat(), "end_exclusive": end.isoformat(), "quarters": len(current),
            "warmup_quarters": int((current["delivery_date"] < SCORE_START).sum()), "truth_exact": True,
            "tolerance": asdict(config.tolerance), "max_absolute_difference_by_quantile": differences}


def _git(*args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


if __name__ == "__main__":
    main()
