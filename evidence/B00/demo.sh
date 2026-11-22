# B00 demo: build the image, run the stack, show the empty service, the non-root user
# and pgvector, then stop. Run from the repository root.
set -euo pipefail
COMPOSE="${COMPOSE:-docker compose}"
export API_PORT="${API_PORT:-8080}"

$COMPOSE up --build --detach --wait --quiet-pull
curl --fail --silent --retry 10 --retry-connrefused --retry-delay 1 "http://localhost:${API_PORT}/openapi.json"
echo
$COMPOSE exec -T api id
$COMPOSE exec -T db psql -U kshitij -d kshitij -tAc \
  "select name, default_version from pg_available_extensions where name = 'vector'"
$COMPOSE down
