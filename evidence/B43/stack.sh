# Steps for demo.sh that handle the browser key and the test number's code, run without
# tracing so neither appears in demo.txt.
set -euo pipefail
PROJECT=project-a1336d01-6a53-4475-bb5
case "$1" in
  web)
    KEY=$(gcloud services api-keys get-key-string "projects/$PROJECT/locations/global/keys/kshitij-web" --project "$PROJECT" --format='value(keyString)')
    docker run --detach --name b43-web --network "$2" -p 127.0.0.1:3000:3000 \
      -e KSHITIJ_API_URL=http://b43-api:8080 -e KSHITIJ_CHAT_URL=http://b43-chat:8080 \
      -e KSHITIJ_FIREBASE_API_KEY="$KEY" \
      -e KSHITIJ_FIREBASE_PROJECT="$PROJECT" -e KSHITIJ_AUTH_TEST_NUMBERS=true \
      -e KSHITIJ_DEPLOY_ENVIRONMENT=dev kshitij-web:b43 >/dev/null
    echo "web app on localhost:3000 -> local API and chat service; sign-in through $PROJECT (test numbers only)"
    ;;
  playwright)
    SECRET=$(gcloud secrets versions access latest --secret kshitij-dev-test-phone --project "$PROJECT")
    KSHITIJ_TEST_PHONE=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['phone'])" "$SECRET")
    KSHITIJ_TEST_CODE=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['code'])" "$SECRET")
    export KSHITIJ_TEST_PHONE KSHITIJ_TEST_CODE
    rm -rf web/test-results
    docker run --rm --network container:b43-web -m 1200m -v "$PWD:/repo" -w /repo/web \
      -e KSHITIJ_TEST_PHONE -e KSHITIJ_TEST_CODE -e KSHITIJ_E2E_TUTOR_LIMIT=1 \
      mcr.microsoft.com/playwright:v1.65.1-noble npx --yes playwright test 2>&1 | grep -v 'npm notice'
    ;;
esac
