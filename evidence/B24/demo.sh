# B24+B25 demo: the built image, the fake model (no live call). B23's small Mathematics
# chapter plus one keyed numeric question. L1-L5 are approved after the vocabulary lock; then
# L6+7 and L8 (every probe key solved independently first, one with a disputed key), the
# back-links, option matching, a draft release compiled from approved records only, and its
# approval, which publishes it. Then the database, read as studio and as a student.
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
$SQL "UPDATE questions SET answer_status = 'nta_key' WHERE question_id = 'DEMO_Q1'"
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

$SQL "INSERT INTO questions (question_id, exam_type, subject, question_text, question_type,
        correct_answer, order_in_paper, section, primary_concept_id, status, answer_status) VALUES
        ('DEMO_Q2', 'jee_mains', 'Mathematics', 'How many integers lie in the domain of \$\\log(6 - x) + \\log(x - 2)\$?',
         'numeric', '3', 2, 'Section B', 'MAT.DEMO.DOM.LOG', 'approved', 'nta_key')"

uv run python evidence/B24/drive.py

$SQL "SELECT template_id, misconception_id, question_type_id, report_display_priority, param_defaults FROM distractor_templates ORDER BY 1"
$SQL "SELECT template_id, wrong_option_sources FROM question_type_templates WHERE wrong_option_sources IS NOT NULL ORDER BY 1"
$SQL "SELECT misconception_id, correct_label, misconception_label, key_check FROM diagnostic_probes ORDER BY 1"
$SQL "SELECT concept_id, position, part, stated, solved, agrees FROM probe_key_checks ORDER BY 1, 2, 3"
$SQL "SELECT concept_id, jsonb_path_query_array(solution_path_tree, '\$[*].wrong_branches') FROM concept_factsheets ORDER BY 1"
$SQL "SELECT d.question_id, o.option_label, d.kind, d.misconception_id, d.distractor_template_id, d.slip_pattern, d.confidence FROM option_diagnoses d JOIN question_options o USING (option_id) ORDER BY 1, 2"
$SQL "SELECT version_id, state, fixture, scope_id, summary->'by_type', published_by FROM content_versions"
$SQL "SELECT question_id, coalesce(option_id::text, 'numeric'), card_type, misconception_id, probe_id FROM diagnostic_cards ORDER BY 1, 2"
$SQL "SELECT question_id, status FROM questions ORDER BY 1"
$SQL "SELECT concept_id, status FROM concept_nodes ORDER BY 1"
$SQL "SELECT kind, state, count(*) FROM review_items GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT task, model, count(*) FROM llm_calls WHERE task IN ('layer_l6', 'layer_l8', 'layer_l8_verify', 'layer_l1b', 'option_match') GROUP BY 1, 2 ORDER BY 1, 2"
# Students read published questions and their cards, never the key checks or diagnoses.
$SQL "SET ROLE student_api_role; SELECT question_id, status FROM questions ORDER BY 1"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM diagnostic_cards WHERE content_version = 'mat-demo-v1'"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM probe_key_checks" || echo "students cannot read key checks"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM option_diagnoses" || echo "students cannot read option diagnoses"
$COMPOSE down --volumes
