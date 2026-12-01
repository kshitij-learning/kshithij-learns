# B31 demo, in the built image against a real Postgres with the fixture loaded and pinned:
# the trajectory reproduced step by step, every event, both split rules, a chapter test that
# counts once at finish, probe refusals; the database keeps gap rows apart; then the B30 load
# test again, now with wrong answers and their gap updates on the answer path.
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
job python -c "from kshitij.db import demo_seed; import os, psycopg
with psycopg.connect(os.environ['DATABASE_URL'], autocommit=True) as c:
    uids = [f'student-{x}' for x in 'abcde'] + [f'load-{i:03d}' for i in range(1, 21)]
    print(sum(demo_seed.student(c, u, u, 'demo')[1] for u in uids), 'students')"

# Demo-only links, so both split rules show on the fixture (doc 15 §5.1a): .04 also belongs
# to Inequalities (cross-concept); .03 belongs only to Log properties (a supporting tool).
$SQL "INSERT INTO misconception_concept_links VALUES ('FIX.MIS.FUNC_DOMAIN.04', 'FIX.MAT.INEQ');
      DELETE FROM misconception_concept_links WHERE misconception_id = 'FIX.MIS.FUNC_DOMAIN.03';
      INSERT INTO misconception_concept_links VALUES ('FIX.MIS.FUNC_DOMAIN.03', 'FIX.MAT.LOG.PROPS');
      SELECT misconception_id || ' -> ' || string_agg(concept_id, ', ' ORDER BY concept_id)
      FROM misconception_concept_links WHERE misconception_id LIKE 'FIX.%' GROUP BY misconception_id ORDER BY 1;"

docker rm -f b31-api >/dev/null 2>&1 || true
trap 'docker rm -f b31-api >/dev/null 2>&1 || true' EXIT
docker run --detach --name b31-api --network "$NET" -p "127.0.0.1:$API_PORT:8080" \
  -e DATABASE_URL="$URL" -e KSHITIJ_GCP_PROJECT=local-dev -e KSHITIJ_CONTENT_VERSION=$VERSION \
  -e KSHITIJ_AUTH_JWKS_FILE=/run/dev-auth/jwks.json -v "$PWD/.dev-auth/jwks.json:/run/dev-auth/jwks.json:ro" \
  "$IMAGE" >/dev/null
curl --fail --silent --retry 30 --retry-all-errors --retry-delay 1 "http://localhost:$API_PORT/readyz"; echo

PYTHONPATH=. uv run python evidence/B31/walkthrough.py "http://localhost:$API_PORT" .dev-auth

# Row-level security without the API: as student_api_role, each student sees only their rows.
A=$($SQL "SELECT student_id FROM students WHERE auth_uid = 'student-a'")
B=$($SQL "SELECT student_id FROM students WHERE auth_uid = 'student-b'")
for who in "$A" "$B"; do
  $SQL "BEGIN; SET LOCAL ROLE student_api_role; SELECT set_config('app.current_student_id', '$who', true) IS NOT NULL;
        SELECT 'gap rows seen', count(*) FROM student_gap_profiles; SELECT 'evidence seen', count(*) FROM gap_evidence;
        SELECT 'probe answers seen', count(*) FROM probe_answers;
        UPDATE student_gap_profiles SET posterior_alpha = 99 WHERE student_id <> '$who'; COMMIT;" | grep -v '^t$' || true
done
$SQL "SELECT 'gap rows stored', count(*), count(DISTINCT student_id) FROM student_gap_profiles"
$SQL "SELECT 'alpha changed by another student', count(*) FROM student_gap_profiles WHERE posterior_alpha = 99"

# The exit's latency check again, with the gap update on the answer path.
uv run python -m tools.loadtest --base "http://localhost:$API_PORT" --keys .dev-auth --project local-dev \
  --students 20 --seconds 120
$SQL "SELECT 'after load: evidence rows', count(*), 'by event', string_agg(DISTINCT event, ',') FROM gap_evidence"

docker rm -f b31-api >/dev/null
$COMPOSE down --volumes
