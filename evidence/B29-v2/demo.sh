# Fixture v2 demo: the answer keys are spread across A-D (printed below from the loaded
# database), the checker refuses keys that all share one letter, and the whole student loop
# still plays in a browser on v2 (this branch's stack; sign-in through dev Identity Platform
# with the test number). The key and the code are handled in stack.sh, untraced.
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
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "
  SELECT 'question key', question_id, option_label FROM question_options WHERE is_correct ORDER BY question_id;
  SELECT 'probe key', probe_id, correct_label FROM diagnostic_probes ORDER BY probe_id;
  SELECT 'keys per letter', option_label, count(*) FROM question_options WHERE is_correct GROUP BY 1, 2 ORDER BY 2;"
job python -c "
from kshitij.content import fixture
try:
    fixture.spread('question', ['A'] * 8)
except ValueError as e:
    print('guard:', e)"

docker rm -f v2-api v2-web >/dev/null 2>&1 || true
trap 'docker rm -f v2-api v2-web >/dev/null 2>&1 || true' EXIT
# The API verifies Identity Platform tokens for the dev project, as dev does.
docker run --detach --name v2-api --network "$NET" -e DATABASE_URL="$URL" \
  -e KSHITIJ_GCP_PROJECT=$PROJECT -e KSHITIJ_CONTENT_VERSION=$VERSION "$IMAGE" >/dev/null
docker build --memory 1500m --quiet --tag kshitij-web:v2 web
bash evidence/B29-v2/stack.sh web "$NET"
curl --fail --silent --retry 20 --retry-all-errors --retry-delay 1 http://localhost:3000/api/health; echo
docker exec v2-web wget -qO- http://v2-api:8080/readyz; echo

bash evidence/B29-v2/stack.sh playwright
mkdir -p evidence/B29-v2/screens
cp web/test-results/*.png evidence/B29-v2/screens/
ls evidence/B29-v2/screens
$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "
  SELECT 'answers', count(*), count(*) FILTER (WHERE NOT is_correct), count(*) FILTER (WHERE chapter_test_id IS NOT NULL) FROM student_answers;
  SELECT 'probe answers', count(*) FROM probe_answers;
  SELECT 'gap rows', concept_id, round((posterior_alpha / (posterior_alpha + posterior_beta))::numeric, 3), confirmed_gap FROM student_gap_profiles;
  SELECT 'chapter tests finished', count(*) FROM chapter_tests WHERE finished_at IS NOT NULL;"
rm -rf web/test-results  # a failure snapshot could hold the typed code
docker rm -f v2-api v2-web >/dev/null
$COMPOSE down --volumes
