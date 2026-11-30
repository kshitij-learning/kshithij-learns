"""Deploy-time database and app roles (baseline §8, §14; B09), run as a Cloud Run job by the
schema owner, never over HTTP.

    python -m kshitij.db.roles login <name> --member-of studio_api_role
        Create (or re-password) a login user in a NOLOGIN group role. The password is read
        from DB_LOGIN_PASSWORD (Secret Manager in the cloud), never from the command line.
    python -m kshitij.db.roles grant <auth_uid> <role> --by <who>
        Grant an app role (user_roles), e.g. `worker` to the Cloud Tasks service account.
        Idempotent; the grant is audited like any other.
"""

import argparse
import os

import psycopg
from psycopg import sql

GROUP_ROLES = ("studio_api_role", "student_api_role")


def login(
    conn: psycopg.Connection[tuple[object, ...]], name: str, group: str, password: str
) -> None:
    if group not in GROUP_ROLES:
        raise ValueError(f"{group} is not one of {', '.join(GROUP_ROLES)}")
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    verb = "ALTER" if exists else "CREATE"
    conn.execute(
        sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
            sql.SQL(verb), sql.Identifier(name), sql.Literal(password)
        )
    )
    conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(name)))


def grant(conn: psycopg.Connection[tuple[object, ...]], uid: str, role: str, by: str) -> bool:
    """True if granted now, False if the role was already held."""
    held = conn.execute(
        "SELECT 1 FROM user_roles WHERE auth_uid = %s AND role = %s AND revoked_at IS NULL",
        (uid, role),
    ).fetchone()
    if held:
        return False
    conn.execute(
        "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES (%s, %s, %s)", (uid, role, by)
    )
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    login_parser = commands.add_parser("login")
    login_parser.add_argument("name")
    login_parser.add_argument("--member-of", required=True, choices=GROUP_ROLES)
    grant_parser = commands.add_parser("grant")
    grant_parser.add_argument("uid")
    grant_parser.add_argument("role")
    grant_parser.add_argument("--by", required=True)
    args = parser.parse_args(argv)

    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if args.command == "login":
            password = os.environ.get("DB_LOGIN_PASSWORD", "")
            if len(password) < 16:
                parser.error("DB_LOGIN_PASSWORD must hold a password of at least 16 characters")
            login(conn, args.name, args.member_of, password)
            print(f"login {args.name} is a member of {args.member_of}")
        else:
            granted = grant(conn, args.uid, args.role, args.by)
            print(f"{'granted' if granted else 'already held'}: {args.role} to {args.uid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
