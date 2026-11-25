# B07 demo: the orchestrator in the built image (HTTP: lock, run, poll, redeliver, conflicts),
# then the exit scenarios (block, approve, resume, budget hold, redelivery) driven by
# evidence/B07/demo.py against the same database.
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

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-ops', 'ops', 'demo-seed'), ('demo-admin', 'admin', 'demo-seed'), ('demo-worker', 'worker', 'demo-seed');
      INSERT INTO concept_nodes (concept_id, subject, level, name) VALUES
        ('K1', 'Mathematics', 5, 'Domain'), ('K2', 'Mathematics', 5, 'Range'), ('K3', 'Mathematics', 5, 'Inverse');
      INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) VALUES
        ('K1', 'Mathematics', 'Functions', 'g1', 1), ('K2', 'Mathematics', 'Functions', 'g1', 2),
        ('K3', 'Mathematics', 'Functions', 'g2', 1)"

mint demo-ops; mint demo-admin; mint demo-worker
RUN='{"pipeline": "dummy", "subject": "Mathematics"}'
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d "$RUN" "$BASE/v1/runs"; echo          # refused: not locked
curl -s -H @.dev-auth/demo-admin.header -H "$JSON" -d '{"subject": "Mathematics"}' "$BASE/v1/manifest/lock"; echo
RUN_ID=$(curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -H 'Idempotency-Key: demo-1' -d "$RUN" "$BASE/v1/runs" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -H 'Idempotency-Key: demo-1' -d "$RUN" "$BASE/v1/runs" \
  | python3 -c 'import json,sys; print("same key, same run:", json.load(sys.stdin)["run_id"])'
sleep 2
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/runs/$RUN_ID"; echo
STEP=$($SQL "SELECT step_id FROM pipeline_steps WHERE step = 'dummy_a' AND entity_id = 'K1'")
curl -s -H @.dev-auth/demo-worker.header -X POST "$BASE/v1/steps/$STEP/execute"; echo   # redelivery: no-op
curl -s -H @.dev-auth/demo-ops.header -X POST "$BASE/v1/runs/$RUN_ID/pause"; echo        # finished runs cannot pause
curl -s -H @.dev-auth/demo-ops.header "$BASE/v1/manifest/K2/layers"; echo
$SQL "SELECT step, entity_id, state, attempts FROM pipeline_steps ORDER BY stage, topic_group, entity_id, step"

DATABASE_URL="postgresql://kshitij:${POSTGRES_PASSWORD:-local-dev-only}@127.0.0.1:${DB_PORT}/kshitij" \
  uv run python evidence/B07/demo.py
$COMPOSE down --volumes
