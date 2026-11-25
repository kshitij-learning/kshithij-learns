# B06 demo: the cost and decision APIs in the built image against a migrated database, after
# smoke calls on the fake provider (free). Decisions are written as later bricks will write
# them; explain then walks the chain. Live run: live.txt.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
JSON='Content-Type: application/json'
SMOKE='{"task": "smoke", "prompt_version": "v1", "tier": "fill", "variables": {"a": "2", "b": "3"}, "entity_type": "concept", "entity_id": "K1"}'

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
        ('demo-ops', 'ops', 'demo-seed'), ('demo-faculty', 'faculty', 'demo-seed')"

mint demo-ops
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d "$SMOKE" "$BASE/v1/llm/generate" > /dev/null
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d "$SMOKE" "$BASE/v1/llm/generate" > /dev/null   # cache hit
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" \
  -d '{"task_type": "RETRIEVAL_QUERY", "texts": [{"text": "domain of a function"}]}' "$BASE/v1/embeddings" > /dev/null

curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/cost/summary"; echo
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/cost/by/model"; echo
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/cost/entity/concept/K1"; echo
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/cost/estimates"; echo
# The raw ledger the figures above must equal.
$SQL "SELECT count(*), sum(cost_usd), count(*) FILTER (WHERE status = 'cache_hit') FROM llm_calls"

# Decisions as B13 and B26 will write them: a card rests on a misconception, which rests on a
# concept mapping of K1.
$SQL "INSERT INTO decision_log (kind, entity_type, entity_id, inputs_ref, outcome, confidence, reason, actor) VALUES
  ('concept_mapping', 'concept', 'K1', '{}', 'mapped', 0.910, 'regex matched the domain phrase', 'system'),
  ('misconception_match', 'misconception', 'M1', '{concept:K1}', 'auto-linked', 0.820, 'option B divides by zero', 'model'),
  ('review', 'card', 'C1', '{misconception:M1,option:Q1-B}', 'approved', NULL, 'wording checked', 'user:demo-faculty')"
$SQL "UPDATE decision_log SET outcome = 'rejected'" || echo "(refused: the decision log is append-only)"

mint demo-faculty
curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/decisions/explain?entity=card:C1"; echo
curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/decisions?kind=review"; echo
curl -s -o /dev/null -w 'faculty on /v1/cost/summary: HTTP %{http_code}\n' -H @.dev-auth/demo-faculty.header "$BASE/v1/cost/summary"
$COMPOSE down --volumes
