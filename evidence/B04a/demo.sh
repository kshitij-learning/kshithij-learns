# B04a demo: POST /v1/llm/generate in the built image against a migrated database, with the
# fake provider (free and deterministic). The live Vertex runs are in live.txt.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
BODY='{"task": "smoke", "prompt_version": "v1", "tier": "fill", "variables": {"a": "2", "b": "3"}}'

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
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo

$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-ops', 'ops', 'demo-seed'), ('demo-student', 'student', 'demo-seed')"
$SQL "SELECT model, endpoint, valid_from, input_per_mtok, output_per_mtok FROM model_prices ORDER BY model, endpoint, valid_from"

mint demo-ops
curl -s -H @.dev-auth/demo-ops.header -H 'Content-Type: application/json' -d "$BODY" "$BASE/v1/llm/generate"; echo
curl -s -H @.dev-auth/demo-ops.header -H 'Content-Type: application/json' -d "$BODY" "$BASE/v1/llm/generate"; echo
curl -s -i -H @.dev-auth/demo-ops.header -H 'Content-Type: application/json' \
  -d '{"task": "nothing", "prompt_version": "v1", "tier": "fill", "variables": {}}' \
  "$BASE/v1/llm/generate" | grep -iE '^(HTTP|content-type)|^\{'; echo
mint demo-student
curl -s -i -H @.dev-auth/demo-student.header -H 'Content-Type: application/json' -d "$BODY" \
  "$BASE/v1/llm/generate" | grep -iE '^HTTP|^\{'; echo

$SQL "SELECT service, task, tier, model, location, status, input_tokens, output_tokens, cost_usd FROM llm_calls ORDER BY created_at"
$SQL "SELECT task, version, left(sha256, 12) FROM prompt_versions"
$COMPOSE down --volumes
