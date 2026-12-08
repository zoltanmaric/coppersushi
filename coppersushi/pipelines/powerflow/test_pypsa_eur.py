from pytest import MonkeyPatch
from coppersushi import REPO
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from coppersushi.pipelines.powerflow.data_sources import networks
from coppersushi.pipelines.powerflow.data_sources import pypsa_eur
from coppersushi.pipelines.market_day import MarketDay

# Upstream's `atlite.default_cutout` in config/config.default.yaml; ours overrides it or inherits it.
UPSTREAM_DEFAULT_CUTOUT = "europe-2013-sarah3-era5"


def test_pin_file_parses_to_url_and_sha() -> None:
    pin = pypsa_eur._read_pin()
    assert pin.url.endswith("/pypsa-eur.git")
    assert len(pin.sha) == 40 and int(pin.sha, 16)


def test_sibling_env_override_wins(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PYPSA_EUR_DIR", str(tmp_path))
    assert pypsa_eur._sibling_dir() == tmp_path


def test_sibling_sits_beside_the_main_checkout(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PYPSA_EUR_DIR", raising=False)
    repo = tmp_path / "github" / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    assert pypsa_eur._sibling_dir(repo) == tmp_path / "github" / "pypsa-eur"


def test_checkout_refuses_modified_tracked_files(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    tracked = tmp_path / "tracked.txt"
    tracked.write_text("x")
    subprocess.run(["git", "add", "tracked.txt"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=tmp_path, check=True)
    tracked.write_text("y")
    with pytest.raises(RuntimeError, match="uncommitted"):
        pypsa_eur._checkout(pypsa_eur.Pin("url", "0" * 40), tmp_path)


def test_checkout_needs_a_git_checkout(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        pypsa_eur._checkout(pypsa_eur.Pin("url", "0" * 40), tmp_path)


def test_solve_selects_the_requested_horizon_output(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    candidate = tmp_path / "candidate.nc"
    copied = []
    commands = []
    monkeypatch.setattr(pypsa_eur, "_sibling_dir", lambda: tmp_path)
    monkeypatch.setattr(pypsa_eur, "_checkout", lambda pin, sibling: None)
    monkeypatch.setattr(pypsa_eur.subprocess, "run", lambda cmd, **kwargs: commands.append(cmd))
    monkeypatch.setattr(pypsa_eur.networks, "candidate", lambda *args: candidate)
    monkeypatch.setattr(pypsa_eur.shutil, "copy2", lambda source, dest: copied.append((source, dest)))
    monkeypatch.setattr(pypsa_eur.networks, "load", lambda path: path)
    monkeypatch.setattr(pypsa_eur.shedding, "reject", lambda network: None)

    assert pypsa_eur.solve() == candidate
    assert copied == [(tmp_path / "results/coppersushi/networks/solved_2024.nc", candidate)]
    assert "solve_networks" in commands[0]


def test_promote_copies_the_candidate_to_the_days_network(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    networks_dir = tmp_path / "networks"
    networks_dir.mkdir()
    candidate = networks_dir / "candidates" / "opf-2013-07-17-bccf56e8-0f1e2d3c-20260909T001532Z.nc"
    candidate.parent.mkdir()
    candidate.write_bytes(b"net")
    monkeypatch.setattr(pypsa_eur.shedding, "reject", lambda n: None)
    monkeypatch.setattr(pypsa_eur.networks, "load", lambda path: path)
    monkeypatch.setattr(pypsa_eur, "REPO", tmp_path)
    monkeypatch.setattr(networks, "NETWORKS_DIR", networks_dir)

    promoted = pypsa_eur.promote(candidate)

    assert promoted == networks_dir / "opf-2013-07-17.nc" and promoted.read_bytes() == b"net"
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert "networks/opf-2013-07-17.nc" in staged



def weather_year_mismatch(config: dict) -> str | None:
    """Report a cutout whose weather year is not the day's, or ``None`` if they agree."""
    cutout = config.get("atlite", {}).get("default_cutout", UPSTREAM_DEFAULT_CUTOUT)
    if not (match := re.search(r"europe-(\d{4})-", cutout)):
        return f"cannot read a year from cutout {cutout!r}"
    day = config["snapshots"]["start"]
    if match.group(1) != day[:4]:
        return f"cutout {cutout!r} is weather year {match.group(1)}, but the day is {day}"
    return None


def test_the_weather_year_follows_the_day() -> None:
    assert weather_year_mismatch(yaml.safe_load(pypsa_eur.CONFIG.read_text())) is None


def test_weather_year_check_detects_a_stale_cutout() -> None:
    stale = {"snapshots": {"start": "2024-08-29"}, "atlite": {"default_cutout": "europe-2013-sarah3-era5"}}
    assert weather_year_mismatch(stale) == (
        "cutout 'europe-2013-sarah3-era5' is weather year 2013, but the day is 2024-08-29"
    )


def test_weather_year_check_catches_the_inherited_default() -> None:
    """With no `atlite` key the run silently inherits upstream's 2013 cutout."""
    mismatch = weather_year_mismatch({"snapshots": {"start": "2024-08-29"}})
    assert mismatch is not None
    assert "2013" in mismatch


def test_the_config_window_is_the_market_day() -> None:
    """What config/coppersushi.yaml must carry: PyPSA-Eur snapshots are naive UTC."""
    assert pypsa_eur.config_window(MarketDay.on("2024-08-29")) == ("2024-08-28 22:00", "2024-08-29 22:00")
    assert pypsa_eur.config_window(MarketDay.on("2013-07-17")) == ("2013-07-16 22:00", "2013-07-17 22:00")


def test_snapshots_are_naive_utc_matching_the_hours() -> None:
    day = MarketDay.on("2024-08-29")
    snapshots = pypsa_eur.snapshots(day)
    assert snapshots.tz is None
    assert list(snapshots) == list(day.hours().tz_localize(None))
