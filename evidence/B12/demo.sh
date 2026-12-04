# B12 demo: transcription in the built image (real pdftotext and poppler), on the real
# 4 April 2026 Shift 2 paper from sources/nta (git-ignored), with the fake model (no live
# call; the live run on two papers in dev waits for the owner's OK). The paper is imported
# from the store, parsed and validated; each subject is read and staged with its pages and
# flags; a re-run calls nothing; faculty approve, edit and reject; a rejected subject runs
# again. Then what the database holds and what a student can see.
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

python3 evidence/B12/drive.py

$SQL "SELECT subject, status, needs_review, count(*) FROM questions GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"
$SQL "SELECT q.subject, count(o.*) FROM questions q JOIN question_options o USING (question_id) GROUP BY 1 ORDER BY 1"
$SQL "SELECT kind, count(*) FROM question_assets GROUP BY 1 ORDER BY 1"
$SQL "SELECT question_id, kind, page, box FROM question_assets WHERE kind = 'diagram' ORDER BY 1"
$SQL "SELECT subject, chunk, first_page, last_page, passed, attempts FROM source.transcriptions ORDER BY transcription_id"
$SQL "SELECT count(*), min(page), max(page) FROM paper_pages"
$SQL "SELECT count(*) AS raw_questions FROM source.question_text_raw"
$SQL "SELECT task, count(*), sum(cost_usd) FROM llm_calls GROUP BY 1 ORDER BY 1"
$SQL "SELECT kind, outcome, count(*) FROM decision_log GROUP BY 1, 2 ORDER BY 1, 2"
$COMPOSE exec -T api sh -c "find $STORE -name '*.png' | sed 's|.*/kshitij-papers/||' | cut -d/ -f1 | sort | uniq -c"
# Students see fixture and published questions only: none of the paper yet, and no source.
$SQL "SET ROLE student_api_role; SELECT count(*) AS questions_a_student_sees FROM questions"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM source.transcriptions" || echo "(refused, as it should be)"
$COMPOSE down --volumes
