"""Migration structure, checked without a database."""

import hashlib
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory

from kshitij.db import migrate

SQL = Path(migrate.__file__).parent / "sql"

# SHA-256 of code/01-03 as shipped in the design pack: B01 imports them unchanged (§11).
PACK_HASHES = {
    "0001_schema_v5_ordered.sql": (
        "768eed64f8c70b3312846012a26317cda562e2e1d76710ac4003c8e911e04074"
    ),
    "0002_schema_v5_gaps.sql": "dc7794969d067ab573f91c8d851262e0ba29f095cf8d5f6781f0597238e04a75",
    "0003_schema_extraction_ext.sql": (
        "0664482843bfd6d1968f1d3b3e2ae716ba693e49a1e729f724149e82d7473500"
    ),
}


def scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(migrate.alembic_config("postgresql://u@h/d"))


def test_revisions_form_one_linear_chain() -> None:
    chain = [(r.revision, r.down_revision) for r in scripts().walk_revisions()]

    assert chain == [
        ("0029", "0028"),
        ("0028", "0027"),
        ("0027", "0026"),
        ("0026", "0025"),
        ("0025", "0024"),
        ("0024", "0023"),
        ("0023", "0022"),
        ("0022", "0021"),
        ("0021", "0020"),
        ("0020", "0019"),
        ("0019", "0018"),
        ("0018", "0017"),
        ("0017", "0016"),
        ("0016", "0015"),
        ("0015", "0014"),
        ("0014", "0013"),
        ("0013", "0012"),
        ("0012", "0011"),
        ("0011", "0010"),
        ("0010", "0009"),
        ("0009", "0008"),
        ("0008", "0007"),
        ("0007", "0006"),
        ("0006", "0005"),
        ("0005", "0004"),
        ("0004", "0003"),
        ("0003", "0002"),
        ("0002", "0001"),
        ("0001", None),
    ]


def test_every_revision_has_exactly_one_upgrade_and_one_downgrade_file() -> None:
    for revision in (
        "0001",
        "0002",
        "0003",
        "0004",
        "0005",
        "0006",
        "0007",
        "0008",
        "0009",
        "0010",
        "0011",
        "0012",
        "0013",
        "0014",
        "0015",
        "0016",
        "0017",
        "0018",
        "0019",
        "0020",
        "0021",
        "0022",
        "0023",
        "0024",
        "0025",
        "0026",
        "0027",
        "0028",
        "0029",
    ):
        files = sorted(p.name for p in SQL.glob(f"{revision}_*.sql"))
        assert len(files) == 2, files
        assert f"{revision}_down.sql" in files


@pytest.mark.parametrize(("name", "digest"), PACK_HASHES.items())
def test_pack_sql_is_imported_byte_for_byte(name: str, digest: str) -> None:
    assert hashlib.sha256((SQL / name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    "url", ["postgresql://u:p@h/d", "postgres://u:p@h/d", "postgresql+psycopg://u:p@h/d"]
)
def test_sqlalchemy_url_uses_the_psycopg_driver(url: str) -> None:
    assert migrate.sqlalchemy_url(url) == "postgresql+psycopg://u:p@h/d"


@pytest.mark.parametrize("url", ["mysql://u@h/d", "h/d", ""])
def test_sqlalchemy_url_rejects_other_databases(url: str) -> None:
    with pytest.raises(ValueError, match="postgresql://"):
        migrate.sqlalchemy_url(url)


def test_percent_encoded_password_survives_config_interpolation() -> None:
    config = migrate.alembic_config("postgresql://u:p%40ss@h/d")

    assert config.get_main_option("sqlalchemy.url") == "postgresql+psycopg://u:p%40ss@h/d"


def test_main_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        migrate.main(["current"])
    assert exit_info.value.code == 2


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["upgrade"], ("upgrade", "head")),
        (["upgrade", "0002"], ("upgrade", "0002")),
        (["downgrade", "base"], ("downgrade", "base")),
        (["current"], ("current", None)),
    ],
)
def test_main_dispatches_to_alembic(
    argv: list[str], expected: tuple[str, str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str | None]] = []
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/d")
    monkeypatch.setattr(command, "upgrade", lambda _c, t: calls.append(("upgrade", t)))
    monkeypatch.setattr(command, "downgrade", lambda _c, t: calls.append(("downgrade", t)))
    monkeypatch.setattr(command, "current", lambda _c: calls.append(("current", None)))

    assert migrate.main(argv) == 0
    assert calls == [expected]
