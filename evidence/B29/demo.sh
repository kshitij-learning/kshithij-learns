# B29 demo, in the built image: the contract checks the fixture; the loader refuses prod and
# loads the fixture into dev once; the cards are in the shared tables, marked fixture; a
# published card cannot change; readiness accepts the pinned fixture version in dev and
# refuses it under a prod configuration.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55442}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
URL="postgresql://kshitij:${POSTGRES_PASSWORD:-local-dev-only}@db:5432/kshitij"
VERSION=fixture-functions-domain-v1

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
IMAGE=$($COMPOSE images api --format json | python3 -c 'import json,sys; d=json.load(sys.stdin); d=d[0] if isinstance(d,list) else d; print(d["Repository"]+":"+d["Tag"])')
NET=$(docker inspect "$($COMPOSE ps -q db)" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}')
job() { docker run --rm --network "$NET" -e DATABASE_URL="$URL" "$@" "$IMAGE" python -m kshitij.content.fixture "${ARGS[@]}"; }

ARGS=(check); job
ARGS=(load); job -e DEPLOY_ENVIRONMENT=prod || echo "exit $? (refused)"
ARGS=(load --by owner); job -e DEPLOY_ENVIRONMENT=dev
ARGS=(load); job -e DEPLOY_ENVIRONMENT=dev                    # idempotent
$SQL "SELECT version_id, fixture, state, published_by FROM content_versions"
$SQL "SELECT card_type, count(*) FROM diagnostic_cards GROUP BY 1 ORDER BY 1"
$SQL "SELECT 'concepts', count(*) FILTER (WHERE fixture), count(*) FILTER (WHERE NOT fixture) FROM concept_nodes
      UNION ALL SELECT 'questions', count(*) FILTER (WHERE fixture), count(*) FILTER (WHERE NOT fixture) FROM questions
      UNION ALL SELECT 'approved fixture rows', count(*) FILTER (WHERE faculty_approved), 0 FROM misconceptions WHERE fixture"
$SQL "SELECT jsonb_pretty(card) FROM diagnostic_cards c JOIN question_options o USING (option_id)
      WHERE c.question_id = 'FIX_Q01' AND o.option_label = 'B'"
$SQL "UPDATE diagnostic_cards SET card_type = card_type" || echo "refused: published cards cannot change"

serve() {  # an API container pinned to the fixture version; prints its readiness
  local name=$1; shift
  docker run --detach --name "$name" --network "$NET" -e DATABASE_URL="$URL" -e KSHITIJ_GCP_PROJECT=local-dev \
    -e KSHITIJ_CONTENT_VERSION=$VERSION "$@" "$IMAGE" >/dev/null
  for _ in $(seq 1 30); do
    if out=$(docker exec "$name" python -c "import urllib.request,urllib.error
try: print(urllib.request.urlopen('http://localhost:8080/readyz').read().decode())
except urllib.error.HTTPError as e: print(e.code, e.read().decode())" 2>/dev/null); then echo "$out"; break; fi
    sleep 1
  done
  docker rm -f "$name" >/dev/null
}
serve b29-dev -v "$PWD/.dev-auth/jwks.json:/run/dev-auth/jwks.json:ro" -e KSHITIJ_AUTH_JWKS_FILE=/run/dev-auth/jwks.json
serve b29-prod -e KSHITIJ_ENVIRONMENT=prod -e KSHITIJ_LLM_PROVIDER=vertex -e KSHITIJ_QUEUE_PROVIDER=cloud_tasks \
  -e KSHITIJ_WORKER_URL=https://worker.example -e KSHITIJ_TASKS_SERVICE_ACCOUNT=tasks@example.iam.gserviceaccount.com \
  -e KSHITIJ_GCP_PROJECT=local-prod
ARGS=(unload); job -e DEPLOY_ENVIRONMENT=dev
$SQL "SELECT count(*) FROM diagnostic_cards"
$COMPOSE down --volumes
