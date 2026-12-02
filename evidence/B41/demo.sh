# B41 demo: the Faculty Studio on this branch's whole stack (Postgres with the fixture, the
# API, the chat service on the fake model, the web app), signing in through dev Identity
# Platform with the demo accounts' test numbers. The seed stages the eight demo drafts (a
# second seed stages none); Demo 1 plays to its new end, where the demo admin, as faculty,
# is refused approving a flagged draft, edits it, rejects one, bulk-approves two and reads
# the stats; then a reset stages the decided drafts again and keeps the decisions.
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
job env $DEMO python -m kshitij.demo.seed seed | python3 -c "import json,sys; d=json.load(sys.stdin); print('seed 1:', [(a['auth_uid'], a['seeded']) for a in d['accounts']], 'review items staged:', d['review_items_staged'])"
job env $DEMO python -m kshitij.demo.seed seed | python3 -c "import json,sys; d=json.load(sys.stdin); print('seed 2:', [(a['auth_uid'], a['seeded']) for a in d['accounts']], 'review items staged:', d['review_items_staged'])"
STATE="SELECT s.auth_uid, (SELECT count(*) FROM student_answers a WHERE a.student_id = s.student_id), (SELECT round((posterior_alpha / (posterior_alpha + posterior_beta))::numeric, 3) || ' confirmed ' || confirmed_gap FROM student_gap_profiles g WHERE g.student_id = s.student_id) FROM students s WHERE s.demo ORDER BY 1"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$STATE"
REVIEW="SELECT 'review items', state, count(*) FROM review_items WHERE kind = 'demo_review' GROUP BY 2 ORDER BY 2; SELECT 'review actions', action, reason_code, count(*) FROM review_actions GROUP BY 2, 3 ORDER BY 2;"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$REVIEW"

docker rm -f b41-api b41-chat b41-web >/dev/null 2>&1 || true
trap 'docker rm -f b41-api b41-chat b41-web >/dev/null 2>&1 || true' EXIT
# The API verifies Identity Platform tokens for the dev project, as dev does.
docker run --detach --name b41-api --network "$NET" -e DATABASE_URL="$URL" \
  -e KSHITIJ_GCP_PROJECT=$PROJECT -e KSHITIJ_CONTENT_VERSION=$VERSION "$IMAGE" >/dev/null
docker run --detach --name b41-chat --network "$NET" -e DATABASE_URL="$URL" \
  -e KSHITIJ_GCP_PROJECT=$PROJECT -e KSHITIJ_CONTENT_VERSION=$VERSION -e KSHITIJ_SERVICE_NAME=kshitij-chat \
  -e KSHITIJ_TUTOR_ENABLED=true -e KSHITIJ_TUTOR_DAILY_MESSAGES=3 "$IMAGE" >/dev/null
docker build --memory 1500m --quiet --tag kshitij-web:b41 web
bash evidence/B41/stack.sh web "$NET"
curl --fail --silent --retry 20 --retry-all-errors --retry-delay 1 http://localhost:3000/api/health; echo
docker exec b41-web wget -qO- http://b41-api:8080/readyz; echo
docker exec b41-web wget -qO- http://b41-chat:8080/readyz; echo

bash evidence/B41/stack.sh playwright
bash evidence/B41/stack.sh demo1
mkdir -p evidence/B41/screens
cp web/test-results/screens/*.png evidence/B41/screens/
echo "after Demo 1 (Asha has practised more; faculty decided four drafts):"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$STATE"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$REVIEW"
job env $DEMO python -m kshitij.demo.seed reset | python3 -c "import json,sys; d=json.load(sys.stdin); print('reset removed:', d['removed'], 'review items staged again:', d['review_items_staged'])"
echo "after reset (back to the seeded start; decisions kept in the audit trail):"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$STATE"
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "$REVIEW"
find web/test-results -name 'video.webm' -path '*Demo-1*' -exec cp {} evidence/B41/demo1-local.webm \;
ls -la evidence/B41/demo1-local.webm
ls evidence/B41/screens
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "
  SELECT 'answers', count(*), count(*) FILTER (WHERE NOT is_correct), count(*) FILTER (WHERE chapter_test_id IS NOT NULL) FROM student_answers;
  SELECT 'probe answers', count(*) FROM probe_answers;
  SELECT 'gap rows', concept_id, round((posterior_alpha / (posterior_alpha + posterior_beta))::numeric, 3), confirmed_gap FROM student_gap_profiles;
  SELECT 'chapter tests finished', count(*) FROM chapter_tests WHERE finished_at IS NOT NULL;
  SELECT 'tutor replies', outcome, count(*) FROM tutor_messages WHERE role = 'tutor' GROUP BY 2 ORDER BY 2;
  SELECT 'tutor tool steps', tool, count(*) FROM tutor_steps GROUP BY 2;"
rm -rf web/test-results  # a failure snapshot could hold the typed code
docker rm -f b41-api b41-chat b41-web >/dev/null
$COMPOSE down --volumes
