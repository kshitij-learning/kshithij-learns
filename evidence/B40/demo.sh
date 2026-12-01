# B40 demo: the web app's checks in Node 22 (as CI runs them), the image built and run, then
# the exit: Playwright signs in to dev Identity Platform with the test number against
# localhost, lands in the student area, sees the maths and the fixture banner, and is refused
# the Studio. The sign-in steps run in signin.sh without tracing, so no code or key is printed.
set -euo pipefail
node22() {
  docker run --rm -m 1800m -v "$PWD:/repo" -w /repo/web -v kshitij-pnpm-store:/store \
    -e COREPACK_ENABLE_DOWNLOAD_PROMPT=0 node:22-alpine sh -c "$1"
}
API=https://kshitij-api-548372255010.asia-south1.run.app

node22 'corepack enable >/dev/null 2>&1; pnpm install --frozen-lockfile --store-dir /store --reporter=silent && pnpm lint --max-warnings 0 && pnpm typecheck && pnpm test && pnpm check:api && pnpm audit --prod --audit-level high'

docker build --memory 1500m --quiet --tag kshitij-web:b40 web
docker rm -f b40-web >/dev/null 2>&1 || true
trap 'docker rm -f b40-web >/dev/null 2>&1 || true' EXIT
bash evidence/B40/signin.sh start "$API"
curl --fail --silent --retry 15 --retry-all-errors --retry-delay 1 http://localhost:3000/api/health; echo
curl --fail --silent --output /dev/null --write-out 'GET /sign-in -> %{http_code}\n' http://localhost:3000/sign-in
curl --silent --write-out '\nGET /api/v1/me without a token -> %{http_code} (from the dev API, through the proxy)\n' http://localhost:3000/api/v1/me
docker exec b40-web id -u
docker image ls kshitij-web:b40 --format 'image size {{.Size}}'

bash evidence/B40/signin.sh playwright
cp web/test-results/app.png evidence/B40/app.png
rm -rf web/test-results  # a failure snapshot could hold the typed code; nothing else is kept
