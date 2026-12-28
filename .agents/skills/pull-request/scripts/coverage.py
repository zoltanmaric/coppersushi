"""Prepare and check the evidence record for a large PR.
Uses the local skill as its rubric.
"""

import argparse
from dataclasses import asdict, dataclass, field
from enum import Enum
import json
from pathlib import Path
import re
import subprocess


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def template_prompts(template: str) -> list[str]:
    """Keep section instructions as well as separately actionable bullet questions."""
    prompts = []
    for section in re.split(r"(?m)(?=^## |^### [0-9]+\. )", template):
        lines = [
            line.strip()
            for line in section.replace("<!--", "").replace("-->", "").splitlines()
            if line.strip() and line.strip() != "None"
        ]
        if not lines:
            continue
        title = (
            lines.pop(0).split(" ", 1)[1].strip()
            if lines[0].startswith(("## ", "### "))
            else ""
        )
        instructions = []
        for line in lines:
            if line.startswith("- ") and line.endswith("?"):
                prompts.append(line[2:])
            else:
                instructions.append(line)
        if title or instructions:
            prompts.append(
                " — ".join(part for part in (title, " ".join(instructions)) if part)
            )
    return prompts


def questions(head: str, tree: set[str]) -> dict[str, str]:
    skill = Path(__file__).resolve().parents[1] / "SKILL.md"
    text = skill.read_text()
    lifecycle = text.split("## Lifecycle protocol\n", 1)[1].split("\n## ", 1)[0]
    handoff = text.split("## Merge readiness for large changes\n", 1)[1].split(
        "\n## ", 1
    )[0]
    review = text.split("## Review findings\n", 1)[1].split("\n## ", 1)[0]
    result = {}
    for prefix, rows in [
        ("lifecycle", re.split(r"(?m)^- ", lifecycle)),
        ("review", re.split(r"\n\s*\n|\n- ", review)),
        ("handoff", handoff.split("\n\n")),
    ]:
        for row in rows:
            if row.strip():
                result[f"{prefix}-{len(result) + 1}"] = " ".join(row.strip().split())
    default_paths = {
        "pull_request_template.md",
        "docs/pull_request_template.md",
        ".github/pull_request_template.md",
    }
    matches = sorted(path for path in tree if path.lower() in default_paths)
    if len(matches) > 1:
        raise SystemExit(
            "Multiple default PR templates at the reviewed commit: "
            + ", ".join(matches)
        )
    if matches:
        template = git("show", f"{head}:{matches[0]}")
    else:
        template = (
            skill.parent / "references" / "pull_request_template.md"
        ).read_text()
    for number, prompt in enumerate(template_prompts(template), start=1):
        result[f"template-{number}"] = prompt
    return result


@dataclass(frozen=True)
class ReviewScope:
    base: str
    head: str
    changed: list[str]
    owner_readmes: list[str]
    questions: dict[str, str]


class Disposition(Enum):
    SUPPORTED = "supported"
    FINDING = "finding"
    EXCLUDED = "excluded"
    OPEN = "open"


@dataclass(frozen=True)
class Answer:
    status: Disposition
    evidence: str
    judgment: str
    counterexample: str = ""


@dataclass(frozen=True)
class Critic:
    reviewer: str = ""
    challenge: str = ""
    disposition: str = ""


@dataclass(frozen=True)
class EvidenceRecord:
    scope: ReviewScope
    answers: dict[str, Answer] = field(default_factory=dict)
    critic: Critic = field(default_factory=Critic)


def scope(base: str, head: str) -> ReviewScope:
    start, end = (
        git("rev-parse", "--verify", f"{rev}^{{commit}}") for rev in (base, head)
    )
    paths = git("diff", "--name-only", f"{start}...{end}").splitlines()
    tree = set(git("ls-tree", "-r", "--name-only", end).splitlines())
    owners = {
        str(parent / "README.md") for path in paths for parent in Path(path).parents
    }
    return ReviewScope(start, end, paths, sorted(owners & tree), questions(end, tree))


def load_record(path: Path, expected: ReviewScope) -> EvidenceRecord:
    """Validate editable JSON and bind its answers to the exact reviewed questions."""
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("expected an evidence object")
    for key, value in asdict(expected).items():
        if data.get(key) != value:
            raise ValueError(
                f"{key} differs from current review scope. Move {path} to an unused "
                "backup path and rerun prepare. Reuse evidence only after matching "
                "the question text."
            )
    critic = data.get("critic")
    if not isinstance(critic, dict) or not all(
        isinstance(critic.get(k, ""), str)
        for k in ("reviewer", "challenge", "disposition")
    ):
        raise ValueError("critic: expected an object with text fields")
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise ValueError("answers: expected an object keyed by question")
    decoded = {}
    for key, answer in answers.items():
        if key not in expected.questions:
            raise ValueError(f"{key}: unknown question")
        if not isinstance(answer, dict):
            raise ValueError(f"{key}: expected an answer object")
        try:
            status = Disposition(answer.get("status"))
        except ValueError as error:
            raise ValueError(f"{key}: missing or invalid disposition") from error
        fields = {}
        for name in ("evidence", "judgment", "counterexample"):
            text = answer.get(name, "")
            if not isinstance(text, str):
                raise ValueError(f"{key}: {name} must be text")
            fields[name] = text
        decoded[key] = Answer(status, **fields)
    return EvidenceRecord(
        expected, decoded, Critic(**{k: critic.get(k, "") for k in asdict(Critic())})
    )


def gaps(record: EvidenceRecord) -> list[str]:
    errors = [
        f"critic: missing {name}"
        for name, value in asdict(record.critic).items()
        if not value.strip()
    ]
    for key in record.scope.questions:
        answer = record.answers.get(key)
        if answer is None:
            errors.append(f"{key}: missing disposition")
        elif not answer.evidence.strip() or not answer.judgment.strip():
            errors.append(f"{key}: missing evidence or judgment")
        elif (
            answer.status == Disposition.SUPPORTED and not answer.counterexample.strip()
        ):
            errors.append(f"{key}: missing counterexample examined")
        elif answer.status == Disposition.OPEN:
            errors.append(f"{key}: open: {answer.judgment}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = scope(args.base, args.head)
    directory = Path(git("rev-parse", "--show-toplevel")) / "data" / "reviews"
    record = directory / f"coverage-{expected.head}.json"
    try:
        if not args.check and not record.exists():
            directory.mkdir(parents=True, exist_ok=True)
            with record.open("x") as out:
                json.dump(
                    {**asdict(expected), "answers": {}, "critic": asdict(Critic())},
                    out,
                    indent=2,
                )
                out.write("\n")
        evidence = load_record(record, expected)
    except (ValueError, OSError) as error:
        raise SystemExit(f"{record}: {error}") from error
    if not args.check:
        print(record.resolve())
        print(record.read_text())
        return
    errors = gaps(evidence)
    if errors:
        raise SystemExit("\n".join(errors))
    print(
        "Every question has a disposition. Verify evidence and outstanding findings "
        "before sign-off."
    )


if __name__ == "__main__":
    main()
