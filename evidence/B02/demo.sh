# B02 demo: the traced, authenticated hello endpoint (§15.5 exit), run in the built image
# against a migrated database. Tokens come from local dev keys; staging and prod refuse them.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
TRACE="4bf92f3577b34da6a3ce929d0e0e4736"

# Minted tokens are written to files and never echoed, so this transcript holds none.
mint() {
  { set +x; } 2>/dev/null
  printf 'Authorization: Bearer %s\n' \
    "$(uv run python -m tools.dev_token mint .dev-auth --uid "$1" --project local-dev)" > ".dev-auth/$1.header"
  set -x
}

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
curl -s "$BASE/readyz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo

$SQL "INSERT INTO students (student_id, auth_uid) VALUES ('00000000-0000-4000-8000-0000000000d1', 'demo-student');
      INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-student', 'student', 'demo-seed'), ('demo-faculty', 'faculty', 'demo-seed')"

curl -s -i "$BASE/v1/me" | grep -iE '^(HTTP|content-type|www-authenticate)|^\{'; echo
mint demo-student
curl -s -i -H @.dev-auth/demo-student.header -H "traceparent: 00-${TRACE}-00f067aa0ba902b7-01" \
  "$BASE/v1/me" | grep -iE '^(HTTP|traceparent)|^\{'; echo
mint demo-faculty
curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/me"; echo

# The server span for the traced request, exported by the console exporter.
sleep 6
$COMPOSE logs api | grep -o "\"trace_id\": \"0x${TRACE}\"" | head -1
$COMPOSE down --volumes
