# B22 demo: the built image, the fake model (no live call). B21's small Mathematics chapter
# (one approved question on its log concept, one locked edge root -> log). L1-L4 are built
# and approved; L9 waits for L4, then templates are built, a prose template refused, and
# approved. The vocabulary is proposed from them, locked by approval, and a locked version is
# shown to be unchangeable. Then the database.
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
$SQL "INSERT INTO concept_edges (from_concept_id, to_concept_id, edge_type, prior_tier, reason,
        faculty_approved, approved_by, approved_at) VALUES ('MAT.DEMO.DOM.ROOT', 'MAT.DEMO.DOM.LOG',
        'prerequisite', 'informed_high', 'core: both read a domain off a condition', true, 'demo-seed', now())"
$SQL "INSERT INTO exam_overlay_yearly_frequency (concept_id, exam_type, year, session, appeared)
        SELECT c.concept_id, 'jee_mains', 2026, s.session,
               c.concept_id = 'MAT.DEMO.DOM.LOG' AND s.session <> 'January Shift 1'
        FROM concept_nodes c, (VALUES ('April Shift 1'), ('April Shift 2'), ('January Shift 1')) s(session)
        WHERE c.level = 5"
$SQL "INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 'demo-seed')"

uv run python evidence/B22/drive.py

$SQL "SELECT template_id, question_type, difficulty_label, parameter_slots, required_components, approved_by FROM question_type_templates ORDER BY 1"
$SQL "SELECT subject, version, scope_id, array_length(concepts, 1), aliases, approved_by FROM vocabulary_locks ORDER BY 1, 2"
$SQL "SELECT subject, version, token, added_in FROM trigger_vocabulary ORDER BY 1, 2, 3"
# A locked version never changes.
$SQL "UPDATE trigger_vocabulary SET definition = 'changed'" || echo "the locked vocabulary refused the update"
$SQL "DELETE FROM vocabulary_locks" || echo "the lock refused the delete"
$SQL "SELECT layer, scope_id, state FROM layer_status ORDER BY 1, 2"
$SQL "SELECT kind, state, count(*) FROM review_items GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT task, count(*), sum(cost_usd) FROM llm_calls GROUP BY 1 ORDER BY 1"
# Students cannot read templates or the vocabulary.
$SQL "SET ROLE student_api_role; SELECT count(*) FROM question_type_templates" || echo "students cannot read question_type_templates"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM trigger_vocabulary" || echo "students cannot read trigger_vocabulary"
$COMPOSE down --volumes
