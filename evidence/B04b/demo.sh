# B04b demo: a Batch API job through POST/GET /v1/llm/batches in the built image against a
# migrated database, with the fake provider (free and deterministic). Live runs: live.txt.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
BODY='{"task": "smoke", "prompt_version": "v1", "tier": "fill", "items": [
  {"key": "q1", "variables": {"a": "2", "b": "3"}},
  {"key": "q2", "variables": {"a": "4", "b": "5"}}]}'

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
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('demo-ops', 'ops', 'demo-seed')"
$SQL "SELECT model, mode, endpoint, valid_from, input_per_mtok, output_per_mtok, cache_storage_per_mtok_hour
      FROM model_prices WHERE endpoint = 'global' ORDER BY model, mode, valid_from"

mint demo-ops
BATCH=$(curl -s -H @.dev-auth/demo-ops.header -H 'Content-Type: application/json' -d "$BODY" \
  "$BASE/v1/llm/batches" | tee /dev/stderr | python3 -c 'import json,sys; print(json.load(sys.stdin)["batch_id"])')
echo
$SQL "SELECT state, reserved_usd FROM llm_batches"
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/llm/batches/$BATCH"; echo   # running
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/llm/batches/$BATCH"; echo   # succeeded, collected

# The same items again: answered from the result cache, never sent, $0.
curl -s -H @.dev-auth/demo-ops.header -H 'Content-Type: application/json' -d "$BODY" "$BASE/v1/llm/batches"; echo

$SQL "SELECT state, provider_job IS NOT NULL, reserved_usd, collected_at IS NOT NULL FROM llm_batches ORDER BY created_at"
$SQL "SELECT c.mode, c.status, c.input_tokens, c.output_tokens, c.cost_usd, p.mode AS priced_as
      FROM llm_calls c LEFT JOIN model_prices p USING (price_id) ORDER BY c.created_at"
$COMPOSE down --volumes
