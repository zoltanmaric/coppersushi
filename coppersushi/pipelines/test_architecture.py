from coppersushi import REPO
"""Finite architectural checks; deliberately not a universal purity proof."""

import ast
from pathlib import Path

from coppersushi import PACKAGE

ILLEGAL_TRANSFORM = REPO / 'coppersushi/pipelines/testdata/io-boundary' / "illegal_transform.py"
NAIVE_TIME = REPO / 'coppersushi/pipelines/testdata/naive-time' / "naive_time.py"

# These are the direct APIs the project currently promises to keep in adapters.
# Dynamic calls and transitive third-party I/O are intentionally outside the check.
IO_IMPORTS = {"shutil", "subprocess", "urllib"}
IO_CALLS = {
    "open",
    "read_bytes",
    "read_csv",
    "read_json",
    "read_parquet",
    "read_text",
    "to_csv",
    "to_json",
    "to_parquet",
    "urlopen",
    "urlretrieve",
    "write_bytes",
    "write_text",
}


def is_boundary(path: Path) -> bool:
    return any(parent.name == "data_sources" for parent in path.relative_to(PACKAGE).parents)


def direct_io_violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = {alias.name.split(".")[0] for alias in node.names}
            for root in roots & IO_IMPORTS:
                violations.append(f"{path.name}:{node.lineno}: import {root}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in IO_IMPORTS:
                violations.append(f"{path.name}:{node.lineno}: import {root}")
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name in IO_CALLS:
                violations.append(f"{path.name}:{node.lineno}: call {name}")
    return violations


def test_transformations_do_not_perform_direct_io() -> None:
    violations = [
        violation
        for path in PACKAGE.rglob("*.py")
        if "testdata" not in path.parts and not path.name.startswith("test_") and not is_boundary(path)
        for violation in direct_io_violations(path)
    ]
    assert violations == []


def test_io_boundary_detects_a_covered_call() -> None:
    assert direct_io_violations(ILLEGAL_TRANSFORM) == ["illegal_transform.py:7: call read_csv"]

# Timestamp constructors state their timezone explicitly (tz=/tzinfo=/utc=).
# tz=None declares deliberate naiveness at a forced third-party boundary
# (PyPSA snapshots); these calls can never be made aware and are banned outright:
ALWAYS_NAIVE_CALLS = {"today", "utcnow", "utcfromtimestamp"}
TIME_CONSTRUCTORS = {"Timestamp", "DatetimeIndex", "date_range", "to_datetime", "datetime", "now", "fromtimestamp"}
TZ_KEYWORDS = {"tz", "tzinfo", "utc"}


def implicit_timezone_violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        keywords = {keyword.arg for keyword in node.keywords}
        if name in ALWAYS_NAIVE_CALLS or (name in TIME_CONSTRUCTORS and not keywords & TZ_KEYWORDS):
            violations.append(f"{path.name}:{node.lineno}: naive {name}")
    return violations


def test_timestamps_state_their_timezone() -> None:
    violations = [
        violation
        for path in PACKAGE.rglob("*.py")
        if "testdata" not in path.parts and not path.name.startswith("test_")
        for violation in implicit_timezone_violations(path)
    ]
    assert violations == []


def test_timezone_check_detects_a_naive_constructor() -> None:
    assert implicit_timezone_violations(NAIVE_TIME) == ["naive_time.py:7: naive Timestamp"]
