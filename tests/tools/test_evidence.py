from collections.abc import Sequence
from pathlib import Path

import pytest

from tools import evidence
from tools.evidence import EMPTY_TREE, Result
from tools.openapi_snapshot import render


class FakeRunner:
    """Returns a scripted result per command prefix and records every call."""

    def __init__(
        self, results: dict[tuple[str, ...], Result] | None = None, real_git: bool = False
    ) -> None:
        self.results = results or {}
        self.real_git = real_git
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, cmd: Sequence[str]) -> Result:
        self.calls.append(tuple(cmd))
        for prefix, result in self.results.items():
            if tuple(cmd[: len(prefix)]) == prefix:
                return result
        if self.real_git and cmd[0] == "git":
            return evidence.run(cmd)
        return Result(0, "ok")


def git(repo: Path, *args: str) -> None:
    result = evidence.run(["git", "-C", str(repo), *args])
    assert result.code == 0, result.output


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "test")
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["old==1"]\n')
    (tmp_path / "kept.py").write_text("a = 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_run_captures_exit_code_and_both_streams() -> None:
    result = evidence.run(["sh", "-c", "echo out; echo err >&2; exit 3"])

    assert result == Result(3, "out\nerr\n")


def test_review_writes_template_and_fails_until_edited(tmp_path: Path) -> None:
    assert evidence.review(tmp_path, "B99") is False
    assert (tmp_path / "REVIEW.md").read_text().startswith("# B99 review")

    (tmp_path / "REVIEW.md").write_text("# B99 review\n\nBuilt the thing.\n")
    assert evidence.review(tmp_path, "B99") is True


def test_lint_runs_every_tool_even_after_a_failure(tmp_path: Path) -> None:
    runner = FakeRunner({("ruff", "check"): Result(1, "E501 line too long")})

    assert evidence.lint(tmp_path, runner) is False
    assert [c[:2] for c in runner.calls] == [("ruff", "check"), ("ruff", "format"), ("mypy",)]
    text = (tmp_path / "lint.txt").read_text()
    assert "E501 line too long" in text
    assert "[ruff check: exit 1]" in text
    assert "[mypy: exit 0]" in text


def test_tests_fail_when_coverage_gate_fails(tmp_path: Path) -> None:
    runner = FakeRunner({("coverage",): Result(2, "TOTAL 70%")})

    assert evidence.tests(tmp_path, runner) is False
    assert f"--junitxml={tmp_path / 'junit.xml'}" in runner.calls[0]
    assert "TOTAL 70%" in (tmp_path / "coverage.txt").read_text()


def test_tests_pass_when_pytest_and_coverage_pass(tmp_path: Path) -> None:
    assert evidence.tests(tmp_path, FakeRunner()) is True


def test_resolve_base_falls_back_to_empty_tree_without_commits() -> None:
    assert evidence.resolve_base("origin/main", FakeRunner()) == "origin/main"
    missing = FakeRunner({("git", "rev-parse"): Result(1, "")})
    assert evidence.resolve_base("origin/main", missing) == EMPTY_TREE


def test_dependencies_reads_project_and_all_groups() -> None:
    text = '[project]\ndependencies = ["a"]\n[dependency-groups]\ndev = ["b"]\nlint = ["c"]\n'

    assert evidence.dependencies(text) == {"a", "b", "c"}
    assert evidence.dependencies("") == set()


def test_size_counts_changed_and_new_files_and_dependency_changes(repo: Path) -> None:
    (repo / "kept.py").write_text("a = 1\nb = 2\n")
    (repo / "new.py").write_text("x = 1\ny = 2\nz = 3\n")
    (repo / "evidence").mkdir()
    (repo / "evidence" / "noise.txt").write_text("ignored\n")
    (repo / "uv.lock").write_text("generated\n" * 50)
    (repo / "pyproject.toml").write_text('[project]\ndependencies = ["new==2"]\n')

    assert evidence.size(repo, "main", evidence.run) is True

    text = (repo / "size.txt").read_text()
    counted, skipped = text.split("Not counted")
    assert "     1  kept.py" in counted
    assert "     3  new.py" in counted
    assert "     5  total" in counted
    assert "    50  uv.lock" in skipped
    assert "evidence/" not in text
    assert "  + new==2" in text
    assert "  - old==1" in text


def test_size_from_empty_tree_reports_no_removed_dependencies(repo: Path) -> None:
    evidence.size(repo, EMPTY_TREE, evidence.run)

    text = (repo / "size.txt").read_text()
    assert "  + old==1" in text
    assert "Dependencies removed:\n  (none)" in text


def test_openapi_diff_against_base(repo: Path) -> None:
    evidence.openapi(repo, "main", evidence.run)
    assert '"title": "Kshitij API"' in (repo / "openapi.diff").read_text()

    (repo / "openapi.json").write_text(render())
    git(repo, "add", "openapi.json")
    git(repo, "commit", "-q", "-m", "snapshot")
    evidence.openapi(repo, "main", evidence.run)
    assert (repo / "openapi.diff").read_text() == "No API change.\n"


def test_demo_fails_without_script_and_records_run_with_it(tmp_path: Path) -> None:
    assert evidence.demo(tmp_path, FakeRunner()) is False
    assert "Missing" in (tmp_path / "demo.txt").read_text()

    (tmp_path / "demo.sh").write_text("echo hello\n")
    assert evidence.demo(tmp_path, evidence.run) is True
    assert "hello" in (tmp_path / "demo.txt").read_text()


def test_main_reports_each_check_and_fails_if_any_fails(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner({("mypy",): Result(1, "error")}, real_git=True)

    assert evidence.main(["B99", "--base", "main"], runner) == 1

    printed = capsys.readouterr().out
    assert "FAIL  lint" in printed
    assert "FAIL  review" in printed
    assert "PASS  size" in printed
    assert (repo / "evidence" / "B99" / "lint.txt").exists()
