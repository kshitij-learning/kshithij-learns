# B08 demo: the review service in the built image. Three dummy drafts are queued (as the build
# loop will queue them), then a faculty user approves one, edits one and rejects one over
# HTTP; then the audit trail, the layer states, the `review` decisions and the stats.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55432}"
BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
JSON='Content-Type: application/json'

# Minted tokens are written to files and never echoed, so this transcript holds none.
mint() {
  { set +x; } 2>/dev/null
  printf 'Authorization: Bearer %s\n' \
    "$(uv run python -m tools.dev_token mint .dev-auth --uid "$1" --project local-dev)" > ".dev-auth/$1.header"
  set -x
}
item() { $SQL "SELECT item_id FROM review_items WHERE entity_id = '$1'"; }

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-faculty', 'faculty', 'demo-seed'), ('demo-ops', 'ops', 'demo-seed'), ('demo-admin', 'admin', 'demo-seed')"
DATABASE_URL="postgresql://kshitij:${POSTGRES_PASSWORD:-local-dev-only}@127.0.0.1:${DB_PORT}/kshitij" \
  uv run python evidence/B08/submit.py
mint demo-faculty; mint demo-ops; mint demo-admin
K1=$(item K1); K2=$(item K2); K3=$(item K3)

curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/review/items?subject=Mathematics"; echo
$SQL "SELECT scope_id, layer, state FROM layer_status ORDER BY 1"                          # staged
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"version": 1}' "$BASE/v1/review/items/$K1/approve"; echo   # 403: ops
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" -H 'Idempotency-Key: k1' -d '{"version": 1}' "$BASE/v1/review/items/$K1/approve"; echo
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" -H 'Idempotency-Key: k1' -d '{"version": 1}' "$BASE/v1/review/items/$K1/approve" \
  | python3 -c 'import json,sys; print("same key replays:", json.load(sys.stdin)["state"])'
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" -d '{"version": 1}' "$BASE/v1/review/items/$K1/approve"; echo      # 409: decided
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" -d '{"version": 1, "payload": {"text": ""}}' "$BASE/v1/review/items/$K2/edit"; echo   # 422: fails the validator
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" \
  -d '{"version": 1, "payload": {"text": "Range: the set of all outputs of f."}}' "$BASE/v1/review/items/$K2/edit"; echo
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" \
  -d '{"version": 1, "reason": "Only bijections have an inverse.", "reason_code": "factually_wrong"}' "$BASE/v1/review/items/$K3/reject"; echo
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/review/items/$K2"; echo
curl -s -H @.dev-auth/demo-admin.header "$BASE/v1/review/stats"; echo

$SQL "SELECT scope_id, layer, state, updated_by FROM layer_status ORDER BY 1"
$SQL "SELECT i.entity_id, a.action, a.version, a.actor, a.diff, a.reason_code FROM review_actions a JOIN review_items i USING (item_id) ORDER BY 1"
$SQL "SELECT entity_id, outcome, actor, reason, inputs_ref FROM decision_log WHERE kind = 'review' ORDER BY 1"
$SQL "UPDATE review_actions SET actor = 'someone-else'" || echo "refused: the audit trail is append-only"
$SQL "SELECT has_table_privilege('student_api_role', 'review_items', 'SELECT') AS runtime_can_read_staged"
$COMPOSE down --volumes
