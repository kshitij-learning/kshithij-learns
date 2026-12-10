# B23 demo: the built image, the fake model (no live call). B22's small Mathematics chapter,
# with the log question's answer key in. L1-L4 and L9 are approved and the vocabulary locked;
# L5 waits for the lock. The bake-off runs both models, staged blind as A and B; the reviewer
# judges, the old bank is loaded and matched, the run is scored by its rule and the chosen
# arm promoted to layer_l5 items, then approved. Then the database.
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

# The old bank for the chapter, as a CSV in the (local) papers folder.
$COMPOSE exec -T api sh -c 'mkdir -p /tmp/kshitij-papers/legacy && cat > /tmp/kshitij-papers/legacy/demo.csv' <<'CSV'
legacy_id,old_node,statement,faculty_approved
OLD.MAT.DOM.01,MAT.FUNC.DOMAIN,The student takes the argument of a logarithm to be non-negative instead of strictly positive.,yes
OLD.MAT.DOM.02,MAT.FUNC.DOMAIN,The student cancels a common factor and keeps the point where it is zero in the domain.,yes
CSV

uv run python evidence/B23/drive.py

$SQL "SELECT m.misconception_id, l.concept_id, m.severity, m.severity_basis, m.evidence_question_ids, m.approved_by FROM misconceptions m JOIN misconception_concept_links l USING (misconception_id) ORDER BY 1"
$SQL "SELECT misconception_id, token, source_concept_id FROM trigger_features ORDER BY 1, 2"
$SQL "SELECT run_id, concept_id, label, tier, status, attempts, verdicts FROM eval.l5_bakeoff ORDER BY 2, 3"
$SQL "SELECT chosen_tier, scored->>'why', promoted_at IS NOT NULL FROM eval.l5_bakeoff_runs"
$SQL "SELECT legacy_id, scope_id, faculty_approved, loaded_by FROM eval.legacy_bank ORDER BY 1"
$SQL "SELECT measured->'reason', measured->'author', confirmed IS NOT NULL FROM eval.l5_recall"
$SQL "SELECT layer, scope_id, state FROM layer_status WHERE layer = 'L5' ORDER BY 2"
$SQL "SELECT kind, state, count(*) FROM review_items GROUP BY 1, 2 ORDER BY 1, 2"
$SQL "SELECT task, model, count(*) FROM llm_calls WHERE task IN ('layer_l5', 'embed') GROUP BY 1, 2 ORDER BY 1, 2"
# Students cannot read misconceptions or anything in the eval schema.
$SQL "SET ROLE student_api_role; SELECT count(*) FROM misconceptions" || echo "students cannot read misconceptions"
$SQL "SET ROLE student_api_role; SELECT count(*) FROM eval.legacy_bank" || echo "students cannot read the golden set"
$COMPOSE down --volumes
