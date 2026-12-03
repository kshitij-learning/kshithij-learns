# B11 demo: paper intake in the built image, on the five real April 2026 NTA PDFs from
# sources/nta (not committed). Each paper uploads, parses (text layer only, no model call)
# and validates: 75 = 60 + 15, four option ids per MCQ, numbers 1–75. Then the refusals: the
# same file again, the same shift as another file, the 2023 two-language layout, a file that
# is not a PDF, and faculty uploading. Then what the database holds.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
export DB_PORT="${DB_PORT:-55432}"
BASE="http://localhost:${API_PORT}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -qtAc"
PDF='Content-Type: application/pdf'
SRC=sources/nta

# Minted tokens are written to files and never echoed, so this transcript holds none.
mint() {
  { set +x; } 2>/dev/null
  printf 'Authorization: Bearer %s\n' \
    "$(uv run python -m tools.dev_token mint .dev-auth --uid "$1" --project local-dev)" > ".dev-auth/$1.header"
  set -x
}
paper() { python3 evidence/B11/show.py; }

test -f .dev-auth/jwks.json || uv run python -m tools.dev_token init .dev-auth
$COMPOSE down --volumes
$COMPOSE up --build --detach --wait --quiet-pull
curl -s --fail --retry 15 --retry-all-errors --retry-delay 1 "$BASE/healthz"; echo
$COMPOSE run --rm api python -m kshitij.db.migrate upgrade head
curl -s --retry 5 --retry-all-errors --fail "$BASE/readyz"; echo
$COMPOSE exec -T api pdftotext -v 2>&1 | head -1
$SQL "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES
        ('demo-faculty', 'faculty', 'demo-seed'), ('demo-ops', 'ops', 'demo-seed')"
mint demo-faculty; mint demo-ops
OPS=.dev-auth/demo-ops.header

# The exit: the five April 2026 papers, each uploaded, parsed and validated.
for f in 4th_april26_shift2 5th_april26_shift1 5th_april26_shift2 6th_april26_shift1 6th_april26_shift2; do
  curl -s -H @$OPS -H "$PDF" --data-binary @"$SRC/jeemains-$f.pdf" "$BASE/v1/papers?filename=jeemains-$f.pdf" > /tmp/kshitij-b11.json
  paper < /tmp/kshitij-b11.json
  ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["paper_id"])' < /tmp/kshitij-b11.json)
  curl -s -X POST -H @$OPS "$BASE/v1/papers/$ID/parse" | paper
  curl -s -X POST -H @$OPS "$BASE/v1/papers/$ID/validate" | paper
done

# Refused: the same file again (renamed), and the same shift from another file.
curl -s -H @$OPS -H "$PDF" --data-binary @"$SRC/jeemains-5th_april26_shift1.pdf" "$BASE/v1/papers?filename=renamed.pdf"; echo
{ cat "$SRC/jeemains-5th_april26_shift1.pdf"; printf '\n%% re-saved\n'; } > /tmp/kshitij-b11-resaved.pdf
curl -s -H @$OPS -H "$PDF" --data-binary @/tmp/kshitij-b11-resaved.pdf "$BASE/v1/papers?filename=resaved.pdf"; echo
# Refused: the 2023 two-language layout, a file that is not a PDF, and faculty uploading.
curl -s -H @$OPS -H "$PDF" --data-binary @"$SRC/jeemains-paper1-2023.pdf" "$BASE/v1/papers?filename=jeemains-paper1-2023.pdf"; echo
printf 'PK\003\004 not a pdf' | curl -s -H @$OPS -H "$PDF" --data-binary @- "$BASE/v1/papers?filename=x.pdf"; echo
curl -s -o /dev/null -w 'faculty upload: %{http_code}\n' -H @.dev-auth/demo-faculty.header -H "$PDF" \
  --data-binary @"$SRC/jeemains-paper2-2023.pdf" "$BASE/v1/papers?filename=y.pdf"

# Faculty read the list and one paper's layout.
curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/papers" \
  | python3 -c 'import json,sys; [print(p["paper_id"], p["session"], p["state"], p["questions"], p["sha256"][:12]) for p in json.load(sys.stdin)["papers"]]'
curl -s -H @.dev-auth/demo-faculty.header "$BASE/v1/papers/JEE_APR26_4S2" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin)["layout"]; [print(q) for q in (d[0], d[19], d[20], d[74])]'

# A second parse replaces the layout; it does not add to it.
curl -s -X POST -H @$OPS "$BASE/v1/papers/JEE_APR26_4S2/parse" | paper

$SQL "SELECT paper_id, session, source_format, state, pages, size_bytes, left(storage_uri, 30) FROM papers ORDER BY paper_id"
$SQL "SELECT paper_id, subject, question_type, count(*) FROM paper_questions GROUP BY 1, 2, 3 ORDER BY 1, 2, 3" | head -6
$SQL "SELECT count(*) AS questions, count(DISTINCT source_question_id) AS ids FROM paper_questions"
$SQL "SELECT count(*) AS options, count(DISTINCT source_option_id) AS ids FROM paper_question_options"
$SQL "SELECT count(*) FROM llm_calls"
$COMPOSE exec -T api sh -c 'ls /tmp/kshitij-papers/papers | wc -l'
$COMPOSE down --volumes
