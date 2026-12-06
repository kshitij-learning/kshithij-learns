# M4 demo (B13-B16): the built image, the real 4 April Shift 2 and 5 April Shift 1 papers
# from sources/nta (git-ignored), the fake model (no live call). Both papers are imported and
# transcribed; faculty approve two subjects; a hand-written key in NTA form is joined (D7);
# duplicates are flagged and the threshold calibrated; a small Mathematics graph is locked
# by SQL (the real one waits for faculty, B10) and questions are mapped (the fake model is
# always confident; tests cover faculty review); the corpus run resumes. Then the database.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55432}"
export BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
PAPER_FILE="sources/nta/jeemains-4th_april26_shift2.pdf"

# Minted tokens are written to files and never echoed, so this transcript holds none.
mint() {
  { set +x; } 2>/dev/null
  printf 'Bearer %s' \
    "$(uv run python -m tools.dev_token mint .dev-auth --uid "$1" --project local-dev)" > ".dev-auth/$1.token"
  set -x
}

test -f "$PAPER_FILE"
test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-faculty', 'faculty', 'demo-seed'), ('demo-ops', 'ops', 'demo-seed')"
mint demo-faculty; mint demo-ops

# The paper store is a folder in the container locally (a bucket in dev): copy the PDF in,
# as `gcloud storage cp` does in dev, for the import route to find.
STORE="$($COMPOSE exec -T api python -c 'import tempfile; print(tempfile.gettempdir())')/kshitij-papers"
$COMPOSE exec -T --user 0 api sh -c "mkdir -p $STORE/incoming && chmod -R a+rwX $STORE"
$COMPOSE cp "$PAPER_FILE" "api:$STORE/incoming/4s2.pdf"
export PAPER_URI="file://$STORE/incoming/4s2.pdf"
$COMPOSE cp sources/nta/jeemains-5th_april26_shift1.pdf "api:$STORE/incoming/5s1.pdf"
export PAPER_URI_2="file://$STORE/incoming/5s1.pdf"

# A small locked Mathematics graph stands in for B10's (which waits for faculty review in dev).
$SQL "INSERT INTO concept_nodes (concept_id, subject, level, name, status)
        SELECT 'MAT.DEMO.' || c, 'Mathematics', 5, n, 'approved' FROM (VALUES
        ('QUAD', 'Quadratic equations'), ('SEQ', 'Sequences and series'), ('PROB', 'Probability'),
        ('MAT', 'Matrices and determinants'), ('VEC', 'Vectors'), ('INT', 'Definite integrals'),
        ('LIM', 'Limits'), ('CONIC', 'Conic sections')) v(c, n)"
$SQL "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position)
        SELECT concept_id, 'Mathematics', 'MAT.DEMO', 'MAT.DEMO', 0 FROM concept_nodes
        WHERE concept_id LIKE 'MAT.DEMO.%'"
$SQL "INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 'demo-seed')"

uv run python evidence/M4/drive.py

$SQL "SELECT paper_id, version, source, jsonb_array_length(entries) FROM answer_keys ORDER BY 1, 2"
$SQL "SELECT subject, answer_status, answer_key_version, count(*) FROM questions GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"
$SQL "SELECT kind, status, count(*) FROM question_duplicates GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT count(*) FILTER (WHERE text_hash IS NOT NULL) AS hashed, count(*) FILTER (WHERE question_embedding IS NOT NULL) AS embedded FROM questions"
$SQL "SELECT signal, status, count(*) FROM concept_mappings GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT concept_signal, count(*) FROM questions WHERE subject = 'Mathematics' GROUP BY 1 ORDER BY 1"
$SQL "SELECT year, session, count(*), count(*) FILTER (WHERE appeared) FROM exam_overlay_yearly_frequency GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT edge_type, count(*) FROM concept_edges GROUP BY 1 ORDER BY 1"
$SQL "SELECT kind, outcome LIKE 'applied%' AS applied, count(*) FROM decision_log WHERE kind = 'concept_mapping' GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT task, count(*), sum(cost_usd) FROM llm_calls GROUP BY 1 ORDER BY 1"
# Students see none of it: keys, duplicates and mappings are studio-only.
$SQL "SET ROLE student_api_role; SELECT count(*) FROM answer_keys" || echo "(refused, as it should be)"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM concept_mappings" || echo "(refused, as it should be)"
$COMPOSE down --volumes
