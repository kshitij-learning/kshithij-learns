# B45 demo: the Demo 1 accounts seeded and reset on this branch's whole stack (Postgres with
# the fixture, the API, the chat service on the fake model, the web app), signing in through
# dev Identity Platform with the demo accounts' test numbers. The seed runs twice (nothing
# changes), the recorded Demo 1 path plays as Asha, the fresh student and the demo admin,
# then a reset puts every demo account back to its start state. The live recording against
# dev follows the merge.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55442}"
URL="postgresql://kshitij:${POSTGRES_PASSWORD:-local-dev-only}@db:5432/kshitij"
VERSION=fixture-functions-domain-v2
PROJECT=project-a1336d01-6a53-4475-bb5
TEST_UID=RdBvv6Ajv8ZDI8lhofJa0pyP9Bm2  # the dev test number's account (B40)
node22() {
  docker run --rm -m 1800m -v "$PWD:/repo" -w /repo/web -v kshitij-pnpm-store:/store \
    -e COREPACK_ENABLE_DOWNLOAD_PROMPT=0 node:22-alpine sh -c "$1"
}

node22 'corepack enable >/dev/null 2>&1; pnpm install --frozen-lockfile --store-dir /store --reporter=silent && pnpm lint --max-warnings 0 && pnpm typecheck && pnpm test && pnpm check:api && pnpm audit --prod --audit-level high'

$COMPOSE down --volumes
$COMPOSE build --quiet api
$COMPOSE up --detach --wait --quiet-pull db
IMAGE=$($COMPOSE config --images | grep -v pgvector | head -1)
NET=$(docker inspect "$($COMPOSE ps -q db)" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}')
job() { docker run --rm --network "$NET" -e DATABASE_URL="$URL" -e DEPLOY_ENVIRONMENT=dev "$IMAGE" "$@"; }
job python -m kshitij.db.migrate upgrade head
job python -m kshitij.content.fixture load --by owner
job python -m kshitij.db.demo_seed student "$TEST_UID" --name "Test student"
DEMO="KSHITIJ_CONTENT_VERSION=$VERSION"
job env $DEMO python -m kshitij.demo.seed seed | python3 -c "import json,sys; d=json.load(sys.stdin); print('seed 1:', [(a['auth_uid'], a['seeded']) for a in d['accounts']])"
job env $DEMO python -m kshitij.demo.seed seed | python3 -c "import json,sys; d=json.load(sys.stdin); print('seed 2:', [(a['auth_uid'], a['seeded']) for a in d['accounts']])"
STATE="SELECT s.auth_uid, (SELECT count(*) FROM student_answers a WHERE a.student_id = s.student_id), (SELECT round((posterior_alpha / (posterior_alpha + posterior_beta))::numeric, 3) || ' confirmed ' || confirmed_gap FROM student_gap_profiles g WHERE g.student_id = s.student_id) FROM students s WHERE s.demo ORDER BY 1"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$STATE"

docker rm -f b45-api b45-chat b45-web >/dev/null 2>&1 || true
trap 'docker rm -f b45-api b45-chat b45-web >/dev/null 2>&1 || true' EXIT
# The API verifies Identity Platform tokens for the dev project, as dev does.
docker run --detach --name b45-api --network "$NET" -e DATABASE_URL="$URL" \
  -e KSHITIJ_GCP_PROJECT=$PROJECT -e KSHITIJ_CONTENT_VERSION=$VERSION "$IMAGE" >/dev/null
docker run --detach --name b45-chat --network "$NET" -e DATABASE_URL="$URL" \
  -e KSHITIJ_GCP_PROJECT=$PROJECT -e KSHITIJ_CONTENT_VERSION=$VERSION -e KSHITIJ_SERVICE_NAME=kshitij-chat \
  -e KSHITIJ_TUTOR_ENABLED=true -e KSHITIJ_TUTOR_DAILY_MESSAGES=3 "$IMAGE" >/dev/null
docker build --memory 1500m --quiet --tag kshitij-web:b45 web
bash evidence/B45/stack.sh web "$NET"
curl --fail --silent --retry 20 --retry-all-errors --retry-delay 1 http://localhost:3000/api/health; echo
docker exec b45-web wget -qO- http://b45-api:8080/readyz; echo
docker exec b45-web wget -qO- http://b45-chat:8080/readyz; echo

bash evidence/B45/stack.sh playwright
mkdir -p evidence/B45/screens
cp web/test-results/*.png evidence/B45/screens/
bash evidence/B45/stack.sh demo1
echo "after Demo 1 (Asha has practised more):"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$STATE"
job env $DEMO python -m kshitij.demo.seed reset | python3 -c "import json,sys; d=json.load(sys.stdin); print('reset removed:', d['removed'])"
echo "after reset (back to the seeded start):"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$STATE"
find web/test-results -name 'video.webm' -path '*Demo-1*' -exec cp {} evidence/B45/demo1-local.webm \;
ls -la evidence/B45/demo1-local.webm
ls evidence/B45/screens
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "
  SELECT 'answers', count(*), count(*) FILTER (WHERE NOT is_correct), count(*) FILTER (WHERE chapter_test_id IS NOT NULL) FROM student_answers;
  SELECT 'probe answers', count(*) FROM probe_answers;
  SELECT 'gap rows', concept_id, round((posterior_alpha / (posterior_alpha + posterior_beta))::numeric, 3), confirmed_gap FROM student_gap_profiles;
  SELECT 'chapter tests finished', count(*) FROM chapter_tests WHERE finished_at IS NOT NULL;
  SELECT 'tutor replies', outcome, count(*) FROM tutor_messages WHERE role = 'tutor' GROUP BY 2 ORDER BY 2;
  SELECT 'tutor tool steps', tool, count(*) FROM tutor_steps GROUP BY 2;"
rm -rf web/test-results  # a failure snapshot could hold the typed code
docker rm -f b45-api b45-chat b45-web >/dev/null
$COMPOSE down --volumes
