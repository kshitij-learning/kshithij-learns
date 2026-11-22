# B01 demo: from an empty database, run the migrations inside the built image (as the Cloud
# Run job will), show the P0 gate counts, roll everything back, and migrate again.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"
SQL="$COMPOSE exec -T db psql -U kshitij -d kshitij -tAc"
MIGRATE="$COMPOSE run --rm api python -m kshitij.db.migrate"
COUNTS="SELECT
  (SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'
     AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version') AS tables,
  (SELECT count(*) FROM pg_views WHERE schemaname = 'public') AS views,
  (SELECT string_agg(indexname, ',') FROM pg_indexes WHERE indexdef ILIKE '%USING hnsw%') AS hnsw"

$COMPOSE down --volumes
$COMPOSE up --detach --wait --quiet-pull db
$COMPOSE build --quiet api
$SQL "$COUNTS"
$MIGRATE upgrade head
$MIGRATE current
$SQL "$COUNTS"
$MIGRATE downgrade base
$SQL "$COUNTS"
$MIGRATE upgrade head
$SQL "$COUNTS"
$COMPOSE down --volumes
