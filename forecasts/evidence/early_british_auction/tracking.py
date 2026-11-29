"""Research tracking for the two independent executions in this study."""
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.metadata import distributions
import platform
import subprocess

import mlflow

from forecasts.execution import data_root
from forecasts.provenance import ROOT

PROPOSAL = "wiki/price-forecasting/research/early-british-auction.md"
FREEZE = "0f4fca2e"


@contextmanager
def execution(name: str) -> Iterator[str]:
    """Start a new MLflow attempt with the exact proposal and runtime before computation."""
    tracking = data_root() / "tracking"
    tracking.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{tracking / 'mlflow.db'}")
    experiment = "GB hourly auction at the DE–LU issue deadline"
    if mlflow.get_experiment_by_name(experiment) is None:
        mlflow.create_experiment(experiment, artifact_location=(tracking / "artifacts").as_uri())
    mlflow.set_experiment(experiment)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    freeze = subprocess.check_output(["git", "rev-parse", FREEZE], cwd=ROOT, text=True).strip()
    with mlflow.start_run(run_name=name, tags={
        "proposal_revision": freeze, "proposal_path": PROPOSAL, "code_revision": revision,
    }) as run:
        proposal = subprocess.check_output(["git", "show", f"{freeze}:{PROPOSAL}"], cwd=ROOT, text=True)
        mlflow.log_text(proposal, "research/proposal.md")
        mlflow.log_artifact(str(ROOT / "forecasts/run-config.json"))
        mlflow.log_dict({"python": platform.python_version(), "platform": platform.platform(),
                         "packages": {d.metadata["Name"]: d.version for d in distributions()}}, "environment.json")
        print(f"MLflow {run.info.run_id}", flush=True)
        yield run.info.run_id
