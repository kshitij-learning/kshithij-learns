from pathlib import Path

import pytest

from tools import openapi_snapshot


def test_write_then_check_passes(tmp_path: Path) -> None:
    path = tmp_path / "openapi.json"

    assert openapi_snapshot.main(["write", "--path", str(path)]) == 0
    assert openapi_snapshot.main(["check", "--path", str(path)]) == 0


def test_check_fails_on_missing_or_stale_snapshot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "openapi.json"
    assert openapi_snapshot.main(["check", "--path", str(path)]) == 1

    path.write_text("{}\n")
    assert openapi_snapshot.main(["check", "--path", str(path)]) == 1
    assert "out of date" in capsys.readouterr().err


def test_render_is_stable_and_sorted() -> None:
    first = openapi_snapshot.render()

    assert first == openapi_snapshot.render()
    assert first.index('"info"') < first.index('"openapi"') < first.index('"paths"')
