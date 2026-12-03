"""Supply saved archive selections to the original issuer inside its pinned image."""

import json
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

from forecasts import daily
from forecasts.config import RunConfig
from forecasts.inputs.market_archive import ArchiveHistory


def main() -> None:
    root = Path("/replay")
    saved = daily.IssuedEdition.model_validate_json((root / "issued.json").read_bytes())

    class SavedArchive(ArchiveHistory):
        def __init__(self, bucket: str, day: object, cutoff: object) -> None:
            if day != saved.delivery_date or cutoff != saved.input_cutoff:
                raise ValueError("Original issuer requested a different delivery date or cutoff")
            object.__setattr__(self, "day", saved.delivery_date)
            object.__setattr__(self, "cutoff", saved.input_cutoff)
            object.__setattr__(self, "results", saved.input_manifest.prices)

    with patch.object(daily, "ArchiveHistory", SavedArchive):
        if not daily.issue_day(saved.delivery_date, None, root / "bundle", root / "replay.json", replay=True,
                               archive_bucket="saved-issue"):
            raise ValueError((root / "replay.json").read_text())
    reproduced = daily.ReconstructedEdition.model_validate_json((root / "replay.json").read_bytes())
    for field in ("run_id", "run_manifest_sha256", "prediction_revision", "source_sha256", "pixi_lock_sha256"):
        if getattr(reproduced, field) != getattr(saved, field):
            raise ValueError(f"Replay image differs from the original issuer for {field}")
    config = RunConfig.from_dict(json.loads((root / "bundle/config.json").read_bytes()))
    compare = run_path(str(root / "compare.py"))["compare"]
    differences = compare(saved.model_dump(mode="json"), reproduced.model_dump(mode="json"), config)
    (root / "verification.json").write_text(json.dumps(differences))


if __name__ == "__main__":
    main()
