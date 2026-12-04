"""Demo seeds, run by the `kshitij-db-admin` job. Each is idempotent.

python -m kshitij.db.demo_seed
    The B09 demo's dummy manifest: three Mathematics nodes in two topic groups, as in the
    B07 demo. Dev only.
python -m kshitij.db.demo_seed clear [--apply]
    Remove the B09 dummy manifest: the Mathematics lock the B09 demo took, K1-K3's manifest
    and layer rows, and the nodes themselves, so B10 can build Mathematics from source. A
    dry run (rolled back) unless --apply. The dummy runs and their steps stay as history.
    Dev only.
python -m kshitij.db.demo_seed student <auth_uid> [--name NAME] [--by WHO]
    A student profile for a sign-in id, with the `student` role (B30 decision 2). Dev
    and staging only: real students sign up through the consent flow (D8, B40/B45).
"""

import argparse
import os
import uuid

import psycopg

from kshitij.db.roles import grant

NODES = (("K1", "Domain", "g1", 1), ("K2", "Range", "g1", 2), ("K3", "Inverse", "g2", 1))


def seed(conn: psycopg.Connection[tuple[object, ...]]) -> int:
    added = 0
    for concept_id, name, group, position in NODES:
        row = conn.execute(
            "INSERT INTO concept_nodes (concept_id, subject, level, name) "
            "VALUES (%s, 'Mathematics', 5, %s) ON CONFLICT DO NOTHING RETURNING concept_id",
            (concept_id, name),
        ).fetchone()
        added += row is not None
        conn.execute(
            "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
            "VALUES (%s, 'Mathematics', 'Functions', %s, %s) ON CONFLICT DO NOTHING",
            (concept_id, group, position),
        )
    return added


CLEAR = (
    (
        "the Mathematics lock",
        "DELETE FROM manifest_locks WHERE subject = 'Mathematics' "
        "AND NOT EXISTS (SELECT 1 FROM node_manifest WHERE subject = 'Mathematics' "
        "AND concept_id <> ALL(%(ids)s))",
    ),
    (
        "layer rows",
        "DELETE FROM layer_status WHERE scope_type = 'node' AND scope_id = ANY(%(ids)s)",
    ),
    ("manifest rows", "DELETE FROM node_manifest WHERE concept_id = ANY(%(ids)s)"),
    ("nodes", "DELETE FROM concept_nodes WHERE concept_id = ANY(%(ids)s)"),
)


class _Rollback(Exception):
    pass


def clear(conn: psycopg.Connection[tuple[object, ...]], apply: bool) -> dict[str, int]:
    """Delete the dummy manifest in one transaction; without `apply`, roll it back. The lock
    goes only if every Mathematics manifest row is a dummy one, so a real lock is never
    lifted. Returns the row count per statement."""
    ids = [concept_id for concept_id, *_ in NODES]
    counts: dict[str, int] = {}
    try:
        with conn.transaction():
            for label, statement in CLEAR:
                counts[label] = conn.execute(statement, {"ids": ids}).rowcount
            if not apply:
                raise _Rollback
    except _Rollback:
        pass
    return counts


def student(
    conn: psycopg.Connection[tuple[object, ...]], auth_uid: str, name: str, by: str
) -> tuple[uuid.UUID, bool]:
    """The student id for `auth_uid`, and whether it was created now."""
    with conn.transaction():
        row = conn.execute(
            "SELECT student_id FROM students WHERE auth_uid = %s", (auth_uid,)
        ).fetchone()
        created = row is None
        if row is None:
            row = conn.execute(
                "INSERT INTO students (student_id, name, target_exam, auth_uid) "
                "VALUES (gen_random_uuid(), %s, 'JEE Main', %s) RETURNING student_id",
                (name, auth_uid),
            ).fetchone()
        grant(conn, auth_uid, "student", by)
    assert row is not None  # noqa: S101 - found or inserted
    assert isinstance(row[0], uuid.UUID)  # noqa: S101
    return row[0], created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kshitij.db.demo_seed")
    sub = parser.add_subparsers(dest="command")
    student_parser = sub.add_parser("student")
    student_parser.add_argument("auth_uid")
    student_parser.add_argument("--name", default="Demo student")
    student_parser.add_argument("--by", default="demo_seed")
    clear_parser = sub.add_parser("clear")
    clear_parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv or [])
    environment = os.environ.get("DEPLOY_ENVIRONMENT")
    if args.command == "student":
        if environment not in ("dev", "staging"):
            print(
                "refused: demo students are seeded only where DEPLOY_ENVIRONMENT is dev or staging"
            )
            return 2
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            student_id, created = student(conn, args.auth_uid, args.name, args.by)
        state = "created" if created else "already present"
        print(f"student {student_id} for {args.auth_uid}: {state}")
        return 0
    if environment != "dev":
        print("refused: the demo manifest is seeded only where DEPLOY_ENVIRONMENT=dev")
        return 2
    if args.command == "clear":
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            counts = clear(conn, args.apply)
        done = "deleted" if args.apply else "dry run, rolled back"
        print(f"demo manifest clear ({done}): " + ", ".join(f"{k} {v}" for k, v in counts.items()))
        return 0
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        added = seed(conn)
    print(f"demo manifest: {added} new nodes, {len(NODES) - added} already present")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
