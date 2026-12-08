# B20 demo: the built image, the fake model (no live call). A small Mathematics chapter
# stands in for B10's graph (which waits for faculty review in dev), with one approved
# past-paper question mapped to its first concept. L1 is refused before the lock, then built
# for the chapter, reviewed (a broken edit refused, two approved, one rejected), read back,
# and re-run. Then the database.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55432}"
export BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
export LOCK="$SQL \"INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 'demo-seed')\""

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
        ('demo-faculty', 'faculty', 'demo-seed'), ('demo-ops', 'ops', 'demo-seed')"
mint demo-faculty; mint demo-ops

$SQL "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name, status) VALUES
        ('MAT.DEMO', 'Mathematics', 2, NULL, 'Relations and functions', 'approved'),
        ('MAT.DEMO.DOM', 'Mathematics', 3, 'MAT.DEMO', 'Domain and range', 'approved'),
        ('MAT.DEMO.DOM.LOG', 'Mathematics', 5, 'MAT.DEMO.DOM', 'Domain of a logarithmic function', 'approved'),
        ('MAT.DEMO.DOM.ROOT', 'Mathematics', 5, 'MAT.DEMO.DOM', 'Domain of a square-root function', 'approved'),
        ('MAT.DEMO.DOM.RANGE', 'Mathematics', 5, 'MAT.DEMO.DOM', 'Range of a rational function', 'approved')"
$SQL "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position)
        SELECT concept_id, 'Mathematics', 'MAT.DEMO', 'MAT.DEMO.DOM', row_number() OVER (ORDER BY concept_id)
        FROM concept_nodes WHERE level = 5"
$SQL "INSERT INTO concept_sources (concept_id, source, line, text, source_sha256) VALUES
        ('MAT.DEMO.DOM.LOG', 'JEE', 14, 'Relations and functions: domain, codomain and range.', 'demo')"
$SQL "INSERT INTO questions (question_id, exam_type, subject, question_text, question_type,
        correct_answer, order_in_paper, section, primary_concept_id, status) VALUES
        ('DEMO_Q1', 'jee_mains', 'Mathematics', 'The domain of \$f(x) = \\log(x^2 - 5x + 6)\$ is',
         'MCQ', 'C', 1, 'Section A', 'MAT.DEMO.DOM.LOG', 'approved')"
$SQL "INSERT INTO question_options (question_id, option_label, option_text, is_correct) VALUES
        ('DEMO_Q1', 'A', '\$(2, 3)\$', false), ('DEMO_Q1', 'B', '\$[2, 3]\$', false),
        ('DEMO_Q1', 'C', '\$(-\\infty, 2) \\cup (3, \\infty)\$', true), ('DEMO_Q1', 'D', '\$\\mathbb{R}\$', false)"

uv run python evidence/B20/drive.py

$SQL "SELECT concept_id, faculty_approved, approved_by, evidence, jsonb_array_length(traps), prompt_version FROM concept_factsheets ORDER BY 1"
$SQL "SELECT scope_id, state FROM layer_status WHERE layer = 'L1' ORDER BY 1"
$SQL "SELECT kind, state, count(*) FROM review_items GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT task, count(*), sum(cost_usd) FROM llm_calls GROUP BY 1 ORDER BY 1"
# Students see no factsheet of a concept that is not published.
$SQL "SET ROLE student_api_role; SELECT count(*) FROM concept_factsheets"
$COMPOSE down --volumes
