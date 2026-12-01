# B40 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.18. Brick definition: §13, §14, §15.5, Milestone 2.
Exit criterion: **sign-in works in `dev`**, with the sign-in guard, client generation, LaTeX rendering and the fixture banner tested.

**Result: met locally against dev, as the brief planned (decision 5).** `demo.txt` builds the web image and runs it on `localhost:3000` against the dev API and dev Identity Platform. Playwright then:

1. **Signed out:** sends a visitor at `/app` to `/sign-in?next=%2Fapp`.
2. **Signs in** with the test phone number. The code comes from Secret Manager and appears nowhere in the transcripts.
3. **Lands on `/app`** with the student role. The screen shows a fixture question with its maths rendered by KaTeX, and the fixture banner (screenshot: `app.png`).
4. **Is refused the Studio:** `/studio` sends the student back to `/app`.
5. **Signs out.**

**Before the role was granted:** the same account's first sign-in landed on "no access yet". `/v1/me` returned the account with no roles. That proves the dev API accepts Identity Platform tokens. The account was then made a student with the admin job (`demo_seed student <uid>`).

**Still to confirm after merge:** your own sign-in on the deployed dev URL (decision 5). The deploy builds the real web image; until then `kshitij-web` runs Google's placeholder (below).

**Web checks (`demo.txt`):**
- **Tests:** 46 Vitest tests pass at 99.3% line coverage (threshold 85%).
- **Static checks:** ESLint shows no warnings, and tsc is clean.
- **Generated client:** matches `openapi.json`.
- **Dependency audit:** no known vulnerabilities in production packages.

**Image:**
- 315 MB, running as uid 1000.
- `/api/health` answers, and `/sign-in` serves.
- `/api/v1/me` without a token returns the dev API's own 401 through the proxy.

**Python suite:** 597 pass, unchanged. The API needed no change.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| Web app | `web/` | Next.js 16 (App Router), React 19, TypeScript strict, Tailwind 4. Node 22 and pnpm |
| Sign-in | `src/app/sign-in`, `src/lib/auth.tsx`, `src/lib/firebase.ts` | **Flow:** phone, then code, through the Firebase JS SDK against Identity Platform.<br>**Test numbers:** with them only, reCAPTCHA is off, and never in prod (`publicConfig`).<br>**Errors:** shown in plain words, with the SDK's code when unexpected |
| Guard | `src/lib/guard.ts`, `src/components/Guarded.tsx` | Three areas gated by role (`/app` student; `/studio` faculty or admin; `/ops` ops or admin), and "no access yet" for no role. Signed-out visitors go to sign-in and come back after; `next` must be a path on this site |
| API client | `src/lib/api-types.ts` (generated), `src/lib/api.ts` | `openapi-typescript` types and `openapi-fetch`. Every call carries the user's ID token. `pnpm check:api` fails when the client is stale |
| Proxy | `src/app/api/v1/[...path]`, `src/lib/proxy.ts` | **Requests:** `/api/v1/*` is forwarded to the API, passing only `Authorization`, `Content-Type`, `Accept` and `Idempotency-Key`.<br>**Responses:** only `Content-Type`, `X-Content-Version`, `Server-Timing`, `WWW-Authenticate` and `Retry-After` come back.<br>**Failures:** 502 `api_unreachable` if the API is down.<br>**Effect:** no CORS, and no cookies cross |
| Maths | `src/lib/math.ts`, `src/components/Math.tsx` | `$…$` and `$$…$$` are rendered by KaTeX with `trust` off. Bad LaTeX shows as a marked error, never a crash. Unbalanced `$` is shown as typed |
| Fixture banner | `src/components/FixtureBanner.tsx` | Shown whenever the content version starts with `fixture-`, and names the version |
| Design tokens | `src/app/globals.css`, `src/components/ui/` | Colours, type and spacing as CSS variables, with light and dark themes and WCAG AA pairs. Button, input and card written shadcn-style in the repo. Visible focus rings |
| Runtime config | `src/lib/config.ts`, `src/app/layout.tsx` | The API URL and sign-in config are read per request, so one image serves every environment |
| Image | `web/Dockerfile` | Multi-stage build to the standalone server on `node:22-alpine`, run as non-root `node` |
| Identity Platform | `infra/dev/web.tf` | **Sign-in:** phone sign-in on test numbers only, one test number with its random code in Secret Manager (`kshitij-dev-test-phone`), and the SMS region allowlist limited to `US`, the test number's country.<br>**Browser key:** `kshitij-web`, for the Identity Toolkit and Secure Token APIs only, from the web URL and `localhost:3000` only |
| Web service | `infra/dev/web.tf` | **`kshitij-web` on Cloud Run:** public like the API, request-billed, scale to zero, at most one instance.<br>**Identity:** its own service account with no project roles.<br>**Health:** startup probe on `/api/health` |
| CI | `.github/workflows/ci.yml` | **Web job:** ESLint, tsc, Vitest, client check, `pnpm audit`, image build and container smoke test.<br>**Deploy:** pushes `web:<sha>`, deploys it after the API, and checks the deployed URL: health, sign-in, and the proxy's 401 |
| E2E | `web/e2e/sign-in.spec.ts`, `evidence/B40/signin.sh` | The Playwright exit run. The secret is read outside the traced script |

## Tests

- **Guard:**
  - **Where each person starts:** by role, including the mixed-role and no-role cases.
  - **Waiting:** while sign-in or roles are still unknown.
  - **Redirects:** signed out to `/sign-in?next=…`; from `/` and `/sign-in` to the person's own area; each area allowed only to its roles (`/application` is not `/app`); "no access" shown only to someone with no role.
  - **`next`:** off-site values are refused.
- **Maths:**
  - **Splitting:** text, inline and display; an escaped `\$`; unbalanced `$`.
  - **Rendering:** KaTeX HTML with MathML.
  - **Bad input:** bad LaTeX shows as a marked error; `\href{javascript:…}` produces no link, and `<script>` no script.
  - **Component:** a question renders.
- **Banner:** shown on `fixture-…` with the version, hidden on real or unknown versions.
- **Proxy:**
  - **Requests:** the URL is joined with each segment encoded once; the method, body and allowed headers are forwarded; cookies are not.
  - **Responses:** `Set-Cookie` is not passed back; GET carries no body; a dead API gives 502.
- **Config:** read from the environment with safe defaults; test-number mode never in prod; the API URL is required.
- **Sign-in state:** loading until Identity Platform reports, then signed in or out; the token is read from the user; sign-out goes through the SDK; with no config it reads as signed out.
- **Client:** sends the bearer token to `/api/v1/me`, sends none when signed out, and `useMe` reports errors.
- **Guarded and Shell:** loading hides protected content; signed-out redirects; the right role sees the area; an unreadable role goes to "no access"; the header names the area and the number and signs out.
- **Routes:** the health probe; the proxy route forwards to `KSHITIJ_API_URL`.
- **End to end (Playwright, against dev):** the five steps above.

## Found and fixed while building

1. **Identity Platform refuses even test numbers outside its SMS region allowlist** (`OPERATION_NOT_ALLOWED`). Only `US` is allowed now, the test number's country.
   - **Why no real SMS can go out:** a real number there would still need a reCAPTCHA token, which the dev client never sends.
   - This is recorded in v0.18 and the Terraform comment.
2. **Firebase pulls in `@grpc/grpc-js` 1.9**, which has a high-severity advisory (GHSA-m9gg-hp2v-232j). It is pinned to ≥ 1.13.6 (now 1.14.7) by a pnpm override, and the audit is clean.
3. **The first `/v1/me` after sign-in can wait for a dev API cold start.** The E2E run allows 20 s for it.
4. **Sign-in errors no longer hide their cause:** an unexpected error shows the SDK's code, for example `auth/operation-not-allowed`.

## What was not built, and why

- **The player, report card, probe and progress screens:** B42.
- **The Studio:** B41.
- **The Ops Console:** B44.
- **Consent, the age gate and real phone OTP:** they wait for D8. No real student signs in.
- **Demo accounts per role and seeded history:** B45. The one test account was made a student by hand.

## Deviations from the baseline

- **Data is read in client components, through a same-origin proxy** (decision 2, v0.18), not in server components as §13 says. Server-side reads would need a session cookie and the Firebase Admin SDK.
- **`kshitij-web` started from Google's placeholder image** (`us-docker.pkg.dev/cloudrun/container/hello`), not a web image.
  - **Why:** building the amd64 image on this Mac ran Colima out of memory and stopped Docker (Colima was restarted with your OK). Your `agentwindtunnel` containers were killed then and have no restart policy, so they are still stopped.
  - **What replaces it:** the first deploy from `main` builds the image on GitHub's amd64 runners and replaces the placeholder, as the API did at B09.

## Dependencies added (web; the Python side adds none)

| Package | Why |
|---|---|
| `next`, `react`, `react-dom` | The web framework named in §14 |
| `firebase` | Identity Platform sign-in in the browser (§14 auth). Only `firebase/app` and `firebase/auth` are imported |
| `@tanstack/react-query` | Data fetching and caching (§14) |
| `openapi-fetch` | The small runtime for the `openapi-typescript` types (§14 API client) |
| `katex` | Maths rendering (§13) |
| `clsx`, `tailwind-merge` | Class composition for the shadcn-style components |
| Dev: `typescript`, `eslint` + `eslint-config-next`, `tailwindcss` + `@tailwindcss/postcss`, `vitest` + `@vitest/coverage-v8` + `jsdom` + Testing Library, `@playwright/test`, `openapi-typescript` | Build, lint, test and client generation (§14 tests: Vitest, Playwright) |

## After merge (dev)

1. **Deploy:** the CI deploy builds and deploys the web image, then checks the deployed URL.
2. **Your sign-in:**
   - **Where:** open https://kshitij-web-548372255010.asia-south1.run.app and sign in with the test number.
   - **Number and code:** `gcloud secrets versions access latest --secret kshitij-dev-test-phone` prints both.
   - **Where it should land:** `/app`, with the question and the banner.

## Open questions

None.

## If it fails, check

- **"Sign-in is not configured":** `KSHITIJ_FIREBASE_API_KEY` or `KSHITIJ_FIREBASE_PROJECT` is unset on `kshitij-web`.
- **`auth/operation-not-allowed`:** the number's country is not in the SMS allowlist (`sms_region_config`).
- **`auth/invalid-app-credential` or a reCAPTCHA prompt:** `KSHITIJ_AUTH_TEST_NUMBERS` is not `true`, or the number is not a test number.
- **`auth/requests-from-referer-…-are-blocked`:** the page's origin is not in the browser key's allowed referrers.
- **Signed in but stuck on "Loading…" or sent to "no access":** check `/api/v1/me` in the browser's network tab.
  - **401:** the API refused the token. It must be issued for this project.
  - **200 with `roles: []`:** grant the role with `demo_seed student <uid>`.
- **502 `api_unreachable`:** `KSHITIJ_API_URL` is wrong, or the API is down.

## The decision I need from you

Approve B40 by merging the PR once CI passes. After the deploy, please sign in once on the dev URL (decision 5) and tell me where you land.

Next is **B42, the student app**: player, report card, probe, progress, chapter test and "why am I seeing this". It needs B30, B31 and B40, all done. Its brief comes first.
