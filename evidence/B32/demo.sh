# B32 demo: the golden conversations, live. The chat service runs in-process against a fresh
# local Postgres (migrated, fixture v2 loaded) with the real Gemini model on Vertex and the
# real Model Armor template in asia-south1, through local credentials that impersonate the
# app's service account. Two passes of twelve cases; each exchange is checked by code, and
# cost and tokens come from the ledger (approved live spend: under $0.25 for B32).
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export DB_PORT="${DB_PORT:-55442}"
URL="postgresql://kshitij:${POSTGRES_PASSWORD:-local-dev-only}@localhost:$DB_PORT/kshitij"

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --detach --wait --quiet-pull db
DATABASE_URL="$URL" uv run python -m kshitij.db.migrate upgrade head

PYTHONPATH=. uv run python evidence/B32/golden.py "$URL" .dev-auth --passes 2 2>&1 \
  | grep -E '^\{"(step|pass|summary)|tutor reply declined'

$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc "
  SELECT 'tutor replies by outcome', outcome, count(*) FROM tutor_messages WHERE role = 'tutor' GROUP BY 2 ORDER BY 2;
  SELECT 'tool steps', tool, count(*) FROM tutor_steps GROUP BY 2 ORDER BY 3 DESC;
  SELECT 'ledger', task, status, count(*), round(sum(cost_usd), 6) FROM llm_calls GROUP BY 2, 3 ORDER BY 2, 3;"
$COMPOSE down --volumes
