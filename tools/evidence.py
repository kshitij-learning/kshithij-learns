"""Build the evidence pack for one brick (baseline §15.2).

Every check runs even when an earlier one fails, and each result is written as it is.
The exit code is non-zero if any check failed, so a failing pack cannot look green.

Usage: uv run python -m tools.evidence B00 [--base origin/main]
"""

from __future__ import annotations

import argparse
import difflib
import subprocess
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from tools.openapi_snapshot import render as render_openapi

# git's well-known empty tree: the base when the repository has no commits yet.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

# Listed in size.txt but not counted as code written for the brick.
NOT_COUNTED = ("uv.lock", "openapi.json", "reference/", "docs/")

REVIEW_TEMPLATE = """# {brick} review

## What was built
## What was not built, and why
## Deviations from the baseline
## Open questions
## If it fails, check
## The decision I need from you
"""


@dataclass(frozen=True)
class Result:
    code: int
    output: str


Runner = Callable[[Sequence[str]], Result]


def run(cmd: Sequence[str]) -> Result:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return Result(proc.returncode, proc.stdout + proc.stderr)


def _record(path: Path, steps: Sequence[tuple[str, Sequence[str]]], runner: Runner) -> bool:
    ok = True
    sections = []
    for label, cmd in steps:
        result = runner(cmd)
        ok = ok and result.code == 0
        sections.append(
            f"$ {' '.join(cmd)}\n{result.output.rstrip()}\n[{label}: exit {result.code}]\n"
        )
    path.write_text("\n".join(sections))
    return ok


def review(out: Path, brick: str) -> bool:
    """REVIEW.md is written by hand; a missing or untouched one fails the pack."""
    path = out / "REVIEW.md"
    template = REVIEW_TEMPLATE.format(brick=brick)
    if not path.exists():
        path.write_text(template)
    return path.read_text() != template


def lint(out: Path, runner: Runner) -> bool:
    steps = [
        ("ruff check", ["ruff", "check", "."]),
        ("ruff format", ["ruff", "format", "--check", "."]),
        ("mypy", ["mypy"]),
    ]
    return _record(out / "lint.txt", steps, runner)


def tests(out: Path, runner: Runner) -> bool:
    junit = f"--junitxml={out / 'junit.xml'}"
    passed = _record(out / "pytest.txt", [("pytest", ["pytest", "-v", junit])], runner)
    covered = _record(out / "coverage.txt", [("coverage", ["coverage", "report"])], runner)
    return passed and covered


def resolve_base(base: str, runner: Runner) -> str:
    found = runner(["git", "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"])
    return base if found.code == 0 else EMPTY_TREE


def dependencies(pyproject: str) -> set[str]:
    if not pyproject:
        return set()
    data = tomllib.loads(pyproject)
    deps = set(data.get("project", {}).get("dependencies", []))
    for group in data.get("dependency-groups", {}).values():
        deps.update(group)
    return deps


def _at_base(base: str, path: str, runner: Runner) -> str:
    shown = runner(["git", "show", f"{base}:{path}"])
    return shown.output if shown.code == 0 else ""


def size(out: Path, base: str, runner: Runner) -> bool:
    rows: list[tuple[str, int]] = []
    for line in runner(["git", "diff", "--numstat", base, "--"]).output.splitlines():
        added, _, name = line.split("\t", 2)
        rows.append((name, int(added) if added.isdigit() else 0))
    for name in runner(["git", "ls-files", "--others", "--exclude-standard"]).output.splitlines():
        rows.append((name, len(Path(name).read_text(errors="replace").splitlines())))
    rows = sorted(r for r in rows if not r[0].startswith("evidence/"))
    counted = [r for r in rows if not r[0].startswith(NOT_COUNTED)]
    skipped = [r for r in rows if r[0].startswith(NOT_COUNTED)]

    before = dependencies(_at_base(base, "pyproject.toml", runner))
    now = dependencies(Path("pyproject.toml").read_text())
    lines = [f"Lines added since {base}"]
    lines += [f"{added:6d}  {name}" for name, added in counted]
    lines += [f"{sum(a for _, a in counted):6d}  total", ""]
    lines += ["Not counted (generated or copied unchanged):"]
    lines += [f"{added:6d}  {name}" for name, added in skipped] or ["  (none)"]
    lines += ["", "Dependencies added:"]
    lines += [f"  + {d}" for d in sorted(now - before)] or ["  (none)"]
    lines += ["Dependencies removed:"]
    lines += [f"  - {d}" for d in sorted(before - now)] or ["  (none)"]
    lines += ["", "The reason for each added dependency is in REVIEW.md."]
    (out / "size.txt").write_text("\n".join(lines) + "\n")
    return True


def openapi(out: Path, base: str, runner: Runner) -> bool:
    old = _at_base(base, "openapi.json", runner).splitlines(keepends=True)
    new = render_openapi().splitlines(keepends=True)
    diff = "".join(difflib.unified_diff(old, new, f"{base}:openapi.json", "current"))
    (out / "openapi.diff").write_text(diff or "No API change.\n")
    return True


def demo(out: Path, runner: Runner) -> bool:
    script = out / "demo.sh"
    if not script.exists():
        (out / "demo.txt").write_text(f"Missing {script}: every brick records a real run.\n")
        return False
    return _record(out / "demo.txt", [("demo", ["bash", "-x", str(script)])], runner)


def build(brick: str, base: str, runner: Runner = run) -> dict[str, bool]:
    out = Path("evidence") / brick
    out.mkdir(parents=True, exist_ok=True)
    base_ref = resolve_base(base, runner)
    return {
        "review": review(out, brick),
        "lint": lint(out, runner),
        "tests": tests(out, runner),
        "size": size(out, base_ref, runner),
        "openapi": openapi(out, base_ref, runner),
        "demo": demo(out, runner),
    }


def main(argv: list[str] | None = None, runner: Runner = run) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brick", help="brick id, for example B00")
    parser.add_argument("--base", default="origin/main", help="git ref the brick is measured from")
    args = parser.parse_args(argv)

    results = build(args.brick, args.base, runner)
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
