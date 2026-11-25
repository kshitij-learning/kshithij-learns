# B05 demo: embeddings, backfill and vector search through the API in the built image
# against a migrated database, with the fake provider (deterministic vectors, free).
# Live runs: live.txt.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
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
short() { python3 -c 'import json,sys; b=json.load(sys.stdin); [e.update(values=e["values"][:3]+["..."]) for e in b.get("embeddings",[])]; print(json.dumps(b))'; }

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('demo-ops', 'ops', 'demo-seed');
      INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name) VALUES
        ('MAT', 'Mathematics', 1, NULL, 'Mathematics'),
        ('MAT.FUNC', 'Mathematics', 2, 'MAT', 'Functions'),
        ('MAT.FUNC.DOMAIN', 'Mathematics', 5, 'MAT.FUNC', 'Domain of a function');
      INSERT INTO questions (question_id, exam_type, subject, question_text, question_type, correct_answer, order_in_paper) VALUES
        ('Q1', 'jee_mains', 'Mathematics', 'Find the domain of f(x) = 1/(x-2).', 'MCQ', 'A', 1),
        ('Q2', 'jee_mains', 'Mathematics', 'What is the domain of sqrt(x)?', 'MCQ', 'B', 2)"

mint demo-ops
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"task_type": "RETRIEVAL_QUERY", "texts": [{"text": "domain of 1/(x-2)"}]}' \
  "$BASE/v1/embeddings" | short
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"kind": "concepts"}' "$BASE/v1/embeddings/backfill"; echo
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"kind": "questions"}' "$BASE/v1/embeddings/backfill"; echo
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"kind": "concepts"}' "$BASE/v1/embeddings/backfill"; echo  # nothing stale
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"query": "where is 1/(x-2) defined", "k": 3}' "$BASE/v1/search/concepts"; echo
curl -s -H @.dev-auth/demo-ops.header -H "$JSON" -d '{"question_id": "Q1", "k": 5}' "$BASE/v1/search/questions"; echo

$SQL "SELECT concept_id, embedding_model, embedding_dim, embedding_task, vector_dims(embedding),
             round((embedding <#> embedding)::numeric, 6) AS minus_length_squared
      FROM concept_nodes ORDER BY concept_id"
$SQL "SELECT task, prompt_version IS NULL, tier, location, status, count(*), sum(cost_usd)
      FROM llm_calls GROUP BY 1, 2, 3, 4, 5 ORDER BY 5"
$COMPOSE down --volumes
