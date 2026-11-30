"""The B09 demo's dummy manifest: three Mathematics nodes in two topic groups, as in the B07
demo. Dev only; run by the `kshitij-db-admin` job (`python -m kshitij.db.demo_seed`).

Idempotent. Refuses unless DEPLOY_ENVIRONMENT is `dev`, so it cannot seed staging or prod.
"""

import os

import psycopg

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


def main() -> int:
    if os.environ.get("DEPLOY_ENVIRONMENT") != "dev":
        print("refused: the demo manifest is seeded only where DEPLOY_ENVIRONMENT=dev")
        return 2
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        added = seed(conn)
    print(f"demo manifest: {added} new nodes, {len(NODES) - added} already present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
