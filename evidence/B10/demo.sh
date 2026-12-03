# B10 demo: the concept graph in the built image, on the committed syllabus text, with the
# fake model (no live call; the live run in dev waits for the owner's OK). Mathematics end
# to end: Pass 1 stages 27 chapters, a re-run calls nothing, edges wait for review, faculty
# approve, Pass 2 writes phrasings, Pass 3 stages edges, the lock names what is missing,
# then locks. Physics Pass 1 shows a JEE-only chapter. Then what the database holds and
# what a student can see.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55432}"
export BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"

# Minted tokens are written to files and never echoed, so this transcript holds none.
mint() {
  { set +x; } 2>/dev/null
  printf 'Bearer %s' \
    "$(uv run python -m tools.dev_token mint .dev-auth --uid "$1" --project local-dev)" > ".dev-auth/$1.token"
  set -x
}

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-faculty', 'faculty', 'demo-seed'), ('demo-ops', 'ops', 'demo-seed'),
        ('demo-admin', 'admin', 'demo-seed')"
mint demo-faculty; mint demo-ops; mint demo-admin

python3 evidence/B10/drive.py

$SQL "SELECT subject, level, status, count(*) FROM concept_nodes GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"
$SQL "SELECT concept_id, source, line, left(text, 60) FROM concept_sources WHERE concept_id LIKE 'MAT.TRIG.%' ORDER BY 1, 2, 3 LIMIT 6"
$SQL "SELECT from_concept_id, to_concept_id, prior_tier, approved_by FROM concept_edges ORDER BY 1 LIMIT 3"
$SQL "SELECT subject, locked_by, (SELECT count(*) FROM node_manifest m WHERE m.subject = l.subject) FROM manifest_locks l"
$SQL "SELECT subject, source, left(sha256, 12), lines FROM graph_sources ORDER BY 1, 2"
$SQL "SELECT task, count(*), sum(cost_usd) FROM llm_calls GROUP BY 1 ORDER BY 1"
$SQL "SELECT kind, outcome, count(*) FROM decision_log GROUP BY 1, 2 ORDER BY 1, 2"
# Students see fixture and published concepts only: none of the graph yet.
$SQL "SET ROLE student_api_role; SELECT count(*) AS concepts_a_student_sees FROM concept_nodes"
$COMPOSE down --volumes
