"""Migrations against a real, empty Postgres + pgvector (baseline B01 exit: doc 00 P0 gate)."""

import datetime
from collections.abc import Iterator

import psycopg
import pytest

from kshitij.db import migrate

# A catalogue fingerprint of the public schema: equal fingerprints mean equal schemas.
SNAPSHOT = {
    "columns": """
        SELECT table_name, column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name <> 'alembic_version'""",
    "indexes": """
        SELECT indexname, indexdef FROM pg_indexes
        WHERE schemaname = 'public' AND tablename <> 'alembic_version'""",
    "constraints": """
        SELECT c.conrelid::regclass::text, c.conname, pg_get_constraintdef(c.oid)
        FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
        WHERE n.nspname = 'public' AND c.conrelid::regclass::text <> 'alembic_version'""",
    "views": "SELECT viewname, definition FROM pg_views WHERE schemaname = 'public'",
    "comments": """
        SELECT c.relname, a.attname, col_description(c.oid, a.attnum)
        FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
        WHERE c.relnamespace = 'public'::regnamespace AND a.attnum > 0
          AND col_description(c.oid, a.attnum) IS NOT NULL""",
    "extensions": "SELECT extname FROM pg_extension WHERE extname = 'vector'",
    "grants": """
        SELECT table_name, grantee, privilege_type FROM information_schema.role_table_grants
        WHERE table_schema = 'public' AND grantee = 'student_api_role'""",
    "column_grants": """
        SELECT table_name, column_name, privilege_type FROM information_schema.column_privileges
        WHERE table_schema = 'public' AND grantee = 'student_api_role'""",
    "policies": """
        SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies
        WHERE schemaname = 'public'""",
    "row_security": """
        SELECT relname FROM pg_class
        WHERE relnamespace = 'public'::regnamespace AND relrowsecurity""",
}


def snapshot(url: str) -> dict[str, list[tuple[object, ...]]]:
    with psycopg.connect(url) as conn:
        return {name: sorted(conn.execute(sql).fetchall()) for name, sql in SNAPSHOT.items()}


def scalar(url: str, sql: str) -> object:
    with psycopg.connect(url) as conn:
        row = conn.execute(sql).fetchone()
    assert row is not None
    return row[0]


def test_from_empty_creates_24_tables_one_view_and_the_hnsw_index(database_url: str) -> None:
    """Doc 00 P0 gate: the pack's schema (code/01-03) plus its fixes, revision 0004."""
    migrate.main(["upgrade", "0004"])

    tables = scalar(
        database_url,
        """SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'
           AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'""",
    )
    views = scalar(database_url, "SELECT count(*) FROM pg_views WHERE schemaname = 'public'")
    hnsw = scalar(
        database_url,
        "SELECT string_agg(indexname, ',') FROM pg_indexes WHERE indexdef ILIKE '%USING hnsw%'",
    )
    assert (tables, views, hnsw) == (24, 1, "idx_questions_embedding")
    assert scalar(database_url, "SELECT version_num FROM alembic_version") == "0004"


def test_head_adds_identity_tables_and_student_row_security(database_url: str) -> None:
    migrate.main(["upgrade", "head"])
    state = snapshot(database_url)

    tables = {row[0] for row in state["columns"]}
    assert {"user_roles", "consents"} <= tables
    assert ("students", "auth_uid", "text", "YES", None) in state["columns"]
    assert state["row_security"] == [
        ("chapter_test_questions",),
        ("chapter_tests",),
        ("concept_factsheets",),  # 0022: approved factsheets of concepts students can see
        ("concept_nodes",),  # 0019: students see fixture and published concepts only
        ("gap_evidence",),
        ("learning_objectives",),  # 0023: approved objectives of concepts students can see
        ("probe_answers",),
        ("question_options",),  # 0020: students see fixture and published questions only
        ("questions",),
        ("student_answers",),
        ("student_gap_profiles",),
        ("tutor_conversations",),
        ("tutor_messages",),
        ("tutor_steps",),
    ]
    # 4 from 0005, 5 for chapter tests (0014), 5 for gaps, probes and evidence (0015),
    # 7 for tutor conversations, messages and steps (0016), 12 for demo resets (0017),
    # 2 for concept nodes (0019), 4 for questions and their options (0020), 2 for
    # factsheets (0022), 2 for learning objectives (0023)
    assert len(state["policies"]) == 43


def test_upgrading_again_changes_nothing(database_url: str) -> None:
    migrate.main(["upgrade", "head"])
    before = snapshot(database_url)

    migrate.main(["upgrade", "head"])

    assert snapshot(database_url) == before


def test_each_downgrade_restores_the_previous_schema_exactly(database_url: str) -> None:
    states = {"base": snapshot(database_url)}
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
        migrate.main(["upgrade", revision])
        states[revision] = snapshot(database_url)

    pairs = (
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
    )
    for revision, previous in pairs:
        migrate.main(["downgrade", previous])
        assert snapshot(database_url) == states[previous], f"downgrade from {revision}"
        migrate.main(["upgrade", revision])
        assert snapshot(database_url) == states[revision], f"re-upgrade to {revision}"

    migrate.main(["downgrade", "base"])
    assert snapshot(database_url) == states["base"]
    assert states["base"]["extensions"] == []


@pytest.fixture
def migrated(database_url: str) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    migrate.main(["upgrade", "head"])
    with psycopg.connect(database_url) as conn:
        conn.execute(
            "INSERT INTO concept_nodes (concept_id, subject, level, name) "
            "VALUES ('MAT.FUNC.DOMAIN', 'Mathematics', 5, 'Domain of a function')"
        )
        yield conn


def test_m1_yearly_frequency_accepts_an_exam_without_shifts(
    migrated: psycopg.Connection[tuple[object, ...]],
) -> None:
    with migrated:
        migrated.execute(
            "INSERT INTO exam_overlay_yearly_frequency (concept_id, exam_type, year, appeared) "
            "VALUES ('MAT.FUNC.DOMAIN', 'bitsat', 2025, true)"
        )
        row = migrated.execute("SELECT session FROM exam_overlay_yearly_frequency").fetchone()
    assert row == ("",)


def test_m1_view_keeps_exam_types_apart(migrated: psycopg.Connection[tuple[object, ...]]) -> None:
    recent = datetime.date.today().year
    rows = [("jee_mains", recent, True), ("bitsat", recent, False), ("bitsat", recent - 1, False)]
    with migrated:
        for exam_type, year, appeared in rows:
            migrated.execute(
                "INSERT INTO exam_overlay_yearly_frequency "
                "(concept_id, exam_type, year, appeared) VALUES ('MAT.FUNC.DOMAIN', %s, %s, %s)",
                (exam_type, year, appeared),
            )
        rates = migrated.execute(
            "SELECT exam_type, recent_rate::float8 FROM exam_overlay_current ORDER BY exam_type"
        ).fetchall()
    assert rates == [("bitsat", 0.0), ("jee_mains", 1.0)]


@pytest.mark.parametrize("signal", ["lexical", "lexical+semantic", "llm", None])
def test_concept_signal_accepts_the_model_neutral_values(
    migrated: psycopg.Connection[tuple[object, ...]], signal: str | None
) -> None:
    with migrated:
        migrated.execute(
            "INSERT INTO questions (question_id, exam_type, subject, question_text, "
            "question_type, order_in_paper, concept_signal) "
            "VALUES ('Q1', 'jee_mains', 'Mathematics', 'text', 'MCQ', 1, %s)",
            (signal,),
        )


def test_concept_signal_rejects_the_old_model_name(
    migrated: psycopg.Connection[tuple[object, ...]],
) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), migrated:
        migrated.execute(
            "INSERT INTO questions (question_id, exam_type, subject, question_text, "
            "question_type, order_in_paper, concept_signal) "
            "VALUES ('Q1', 'jee_mains', 'Mathematics', 'text', 'MCQ', 1, 'haiku')"
        )
