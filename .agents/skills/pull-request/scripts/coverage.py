"""Prepare and check the evidence record for a large PR. Uses the local skill as its rubric."""
import argparse
import json
from pathlib import Path
import re
import subprocess


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def questions(head: str) -> dict[str, str]:
    skill = Path(__file__).resolve().parents[1] / "SKILL.md"
    text = skill.read_text()
    lifecycle = text.split("## Lifecycle protocol\n", 1)[1].split("\n## ", 1)[0]
    handoff = text.split("## Merge readiness for large changes\n", 1)[1].split("\n## ", 1)[0]
    review = text.split("## Review findings\n", 1)[1].split("\n## ", 1)[0]
    result = {}
    for prefix, rows in [("lifecycle", re.split(r"(?m)^- ", lifecycle)),
                         ("review", re.split(r"\n\s*\n|\n- ", review)),
                         ("handoff", handoff.split("\n\n"))]:
        for row in rows:
            if row.strip():
                result[f"{prefix}-{len(result) + 1}"] = " ".join(row.strip().split())
    template = git("show", f"{head}:.github/pull_request_template.md")
    for number, prompt in enumerate(re.findall(r"(?m)^- (.+\?)$", template), start=1):
        result[f"template-{number}"] = prompt
    return result


def scope(base: str, head: str) -> dict:
    start, end = (git("rev-parse", "--verify", f"{rev}^{{commit}}") for rev in (base, head))
    paths = git("diff", "--name-only", f"{start}...{end}").splitlines()
    tree = set(git("ls-tree", "-r", "--name-only", end).splitlines())
    owners = {str(parent / "README.md") for path in paths for parent in Path(path).parents}
    return {"base": start, "head": end, "changed": paths, "owner_readmes": sorted(owners & tree),
            "questions": questions(end), "answers": {},
            "critic": {"reviewer": "", "challenge": "", "disposition": ""}}


def gaps(record: dict, expected: dict) -> list[str]:
    errors = [key + " differs from current review scope" for key in expected
              if key not in {"answers", "critic"} and expected[key] != record.get(key)]
    critic = record.get("critic", {})
    for field in expected["critic"]:
        value = critic.get(field) if isinstance(critic, dict) else None
        if not isinstance(value, str) or not value.strip():
            errors.append(f"critic: missing {field}")
    answers = record.get("answers", {})
    if isinstance(answers, dict):
        errors.extend(f"{key}: unknown question" for key in answers.keys() - expected["questions"].keys())
    for key in expected["questions"]:
        answer = answers.get(key, {}) if isinstance(answers, dict) else {}
        if not isinstance(answer, dict) or answer.get("status") not in {"supported", "finding", "excluded", "open"}:
            errors.append(f"{key}: missing disposition")
        elif not all(isinstance(answer.get(field), str) and answer[field].strip()
                     for field in ("evidence", "judgment")):
            errors.append(f"{key}: missing evidence or judgment")
        elif answer["status"] == "supported" and not str(answer.get("counterexample") or "").strip():
            errors.append(f"{key}: missing counterexample examined")
        elif answer["status"] == "open":
            errors.append(f"{key}: open: {answer['judgment']}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = scope(args.base, args.head)
    directory = Path(git("rev-parse", "--show-toplevel")) / "data" / "reviews"
    record = directory / f"coverage-{expected['head']}.json"
    if not args.check:
        if not record.exists():
            directory.mkdir(parents=True, exist_ok=True)
            record.write_text(json.dumps(expected, indent=2) + "\n")
        print(record.resolve())
        print(record.read_text())
        return
    errors = gaps(json.loads(record.read_text()), expected)
    if errors:
        raise SystemExit("\n".join(errors))
    print("Every question has a disposition. Verify evidence and outstanding findings before sign-off.")


if __name__ == "__main__":
    main()
