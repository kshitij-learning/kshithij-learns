# B18 demo: the build loop in the built image, on the fake model (no cloud account, no spend).
# The dummy contract runs once for an item: the first answer breaks both rules, the repair
# fixes one, the escalation to the author tier passes, and the card is staged for review.
# A second run for the same item does nothing. A "stubborn" item never passes and lands in
# the human queue, flagged, where faculty are refused approving it as it stands and fix it by
# editing. Then the ledger rows, the decisions and the review items the runs left.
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
trace() { python3 -c '
import json, sys
d = json.load(sys.stdin)
if "attempts" not in d: print(d); raise SystemExit
print(d["status"], "item", d["item_id"], "cost", d["cost_usd"])
for a in d["attempts"]:
    print(" ", a["number"], a["step"], a["tier"], "passed" if not a["violations"] else [v["rule"] for v in a["violations"]])'; }

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-faculty', 'faculty', 'demo-seed'), ('demo-ops', 'ops', 'demo-seed')"
mint demo-faculty; mint demo-ops

curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/build/contracts"; echo
# The exit: one forced repair and one escalation, then staged.
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"entity_id": "item-1", "subject": "Mathematics"}' \
  "$BASE/v1/build/dummy_card/run" | trace
# Again: the item waits for review, so nothing is called.
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"entity_id": "item-1", "subject": "Mathematics"}' \
  "$BASE/v1/build/dummy_card/run" | trace
# Never passes: three attempts, then the human queue.
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"entity_id": "stubborn-1", "subject": "Mathematics"}' \
  "$BASE/v1/build/dummy_card/run" | trace
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" -d '{"entity_id": "item-2", "subject": "Mathematics"}' \
  "$BASE/v1/build/dummy_card/run"; echo   # 403: faculty review, they do not run builds

STUBBORN=$($SQL "SELECT item_id FROM review_items WHERE entity_id = 'stubborn-1'")
curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/review/items/$STUBBORN" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print("human queue:", d["state"], d["draft"], [f["message"] for f in d["flags"]])'
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" -d '{"version": 1}' "$BASE/v1/review/items/$STUBBORN/approve"; echo   # 422
curl -s -H @.dev-auth/demo-faculty.header -H "$JSON" \
  -d '{"version": 1, "payload": {"title": "Domain of a function", "summary": "Faculty wrote this summary by hand."}}' \
  "$BASE/v1/review/items/$STUBBORN/edit" | python3 -c 'import json,sys; d=json.load(sys.stdin); print("edited:", d["state"], d["final"])'

$SQL "SELECT entity_id, task, model, status, round(cost_usd, 6) FROM llm_calls WHERE entity_type = 'dummy' ORDER BY created_at"
$SQL "SELECT entity_id, kind, alternatives->>'rule', alternatives->>'attempt', alternatives->>'step', alternatives->>'to' FROM decision_log WHERE entity_type = 'dummy' ORDER BY created_at, kind DESC"
$SQL "SELECT entity_id, kind, state, jsonb_array_length(flags) FROM review_items ORDER BY entity_id"
$COMPOSE down --volumes
