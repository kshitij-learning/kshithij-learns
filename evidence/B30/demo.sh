# B30 demo, in the built image against a real Postgres: the fixture is loaded and pinned; a
# student practises and gets every card type, a right answer gets none, a report reads back
# only for its owner, a chapter test withholds marks until it is finished; the database
# itself keeps students apart; then the load test measures server p95 (the exit).
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55442}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
URL="postgresql://kshitij:${POSTGRES_PASSWORD:-local-dev-only}@db:5432/kshitij"
VERSION=fixture-functions-domain-v1

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE build --quiet api
$COMPOSE up --detach --wait --quiet-pull db
IMAGE=$($COMPOSE config --images | grep -v pgvector | head -1)
NET=$(docker inspect "$($COMPOSE ps -q db)" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}')
job() { docker run --rm --network "$NET" -e DATABASE_URL="$URL" -e DEPLOY_ENVIRONMENT=dev "$IMAGE" "$@"; }

job python -m kshitij.db.migrate upgrade head
job python -m kshitij.content.fixture load --by owner
job python -m kshitij.db.demo_seed student student-a --name "Student A"
job python -m kshitij.db.demo_seed student student-b --name "Student B"
job python -m kshitij.db.demo_seed student student-a                    # idempotent
job python -c "from kshitij.db import demo_seed; import os, psycopg
with psycopg.connect(os.environ['DATABASE_URL'], autocommit=True) as c:
    print(sum(demo_seed.student(c, f'load-{i:03d}', 'Load', 'demo')[1] for i in range(1, 21)), 'load-test students')"

docker rm -f b30-api >/dev/null 2>&1 || true
trap 'docker rm -f b30-api >/dev/null 2>&1 || true' EXIT
docker run --detach --name b30-api --network "$NET" -p "127.0.0.1:$API_PORT:8080" \
  -e DATABASE_URL="$URL" -e KSHITIJ_GCP_PROJECT=local-dev -e KSHITIJ_CONTENT_VERSION=$VERSION \
  -e KSHITIJ_AUTH_JWKS_FILE=/run/dev-auth/jwks.json -v "$PWD/.dev-auth/jwks.json:/run/dev-auth/jwks.json:ro" \
  "$IMAGE" >/dev/null
curl --fail --silent --retry 30 --retry-all-errors --retry-delay 1 "http://localhost:$API_PORT/readyz"; echo

PYTHONPATH=. uv run python evidence/B30/walkthrough.py "http://localhost:$API_PORT" .dev-auth

# Row-level security without the API: as student_api_role, each student sees only their rows.
A=$($SQL "SELECT student_id FROM students WHERE auth_uid = 'student-a'")
B=$($SQL "SELECT student_id FROM students WHERE auth_uid = 'student-b'")
for who in "$A" "$B"; do
  $SQL "BEGIN; SET LOCAL ROLE student_api_role; SELECT set_config('app.current_student_id', '$who', true) IS NOT NULL;
        SELECT 'answers seen', count(*) FROM student_answers; SELECT 'tests seen', count(*) FROM chapter_tests; COMMIT;"
done
$SQL "SELECT 'answers stored', count(*), count(DISTINCT student_id) FROM student_answers"

# The exit: 20 students for 2 minutes against the same container, server p95 per endpoint.
uv run python -m tools.loadtest --base "http://localhost:$API_PORT" --keys .dev-auth --project local-dev \
  --students 20 --seconds 120
$SQL "SELECT 'answers after load', count(*) FROM student_answers"

docker rm -f b30-api >/dev/null
$COMPOSE down --volumes
