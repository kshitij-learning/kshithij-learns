import { expect, type Page } from "@playwright/test";

// Shared by the recorded demo: signing in, and the operator's tour, which only reads.
// The accounts' numbers and codes come from Secret Manager (kshitij-dev-demo-accounts)
// through KSHITIJ_DEMO_ACCOUNTS, never git.
export const accounts = JSON.parse(process.env.KSHITIJ_DEMO_ACCOUNTS ?? "{}") as Record<
  string,
  { phone: string; code: string }
>;
export const SETTLE = 25_000;

/** The recording is public: hide the test number and the code wherever the app shows them. */
export async function hideSignIn(page: Page) {
  await page.addInitScript(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(
      "#phone, #code { -webkit-text-security: disc } label[for=code], header span:has(+ button) { visibility: hidden }",
    );
    document.adoptedStyleSheets = [sheet];
  });
}

export async function signIn(page: Page, uid: string, lands: RegExp) {
  const { phone, code } = accounts[uid] as { phone: string; code: string };
  await page.goto("/sign-in");
  await page.getByLabel("Phone number").fill(phone);
  await page.getByRole("button", { name: "Send code" }).click();
  await page.locator("#code").fill(code);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(lands, { timeout: SETTLE });
}

export async function shot(page: Page, name: string) {
  await page.screenshot({ path: `test-results/screens/${name}.png` }); // for the evidence pack
}

export async function pause(page: Page) {
  await page.waitForTimeout(2000); // so the recording can be followed
}

/** Chapters and the Ops Console as the demo admin. `cardId`: a report card to explain. */
export async function operatorTour(page: Page, cardId: string) {
  // Chapters (B47): both chapters are live.
  await page.getByRole("link", { name: "Chapters", exact: true }).click();
  const row = (name: string | RegExp) => page.getByTestId("chapter-row").filter({ hasText: name });
  await expect(row("Conic Sections")).toContainText("Live for students", { timeout: SETTLE });
  await expect(row(/Sequences? and Series/)).toContainText("Live for students");
  await pause(page);
  await shot(page, "20-chapters");
  await row("Conic Sections").getByRole("link").click();
  const release = page.getByRole("region", { name: "6. Release" });
  await expect(release).toContainText("Live for students", { timeout: SETTLE });

  // Going live (B48): what it would change is said first. Cancelled: nothing is changed.
  const earlier = release.getByRole("listitem").filter({ hasText: "mat-conics-v2" });
  await earlier.getByRole("button", { name: "Go live" }).click();
  await expect(release.getByRole("group", { name: "Confirm" })).toContainText("instead of");
  await release.scrollIntoViewIfNeeded();
  await pause(page);
  await shot(page, "21-go-live-confirm");
  await release.getByRole("button", { name: "Cancel" }).click();

  // The Ops Console (B44): budget and connections, cost, a card's whole history.
  await page.getByRole("link", { name: "Ops Console" }).click();
  await expect(page.getByRole("heading", { name: "Model budget today (UTC)" })).toBeVisible({ timeout: SETTLE });
  await pause(page);
  await shot(page, "22-ops-status");
  await page.getByRole("link", { name: "Cost", exact: true }).click();
  await expect(page.getByText("Estimate against actual, all time")).toBeVisible({ timeout: SETTLE });
  await expect(page.getByText("By task")).toBeVisible({ timeout: SETTLE });
  await pause(page);
  await shot(page, "23-ops-cost");
  await page.getByRole("link", { name: "Decisions", exact: true }).click();
  await page.getByLabel("Explain a record").fill(`diagnostic_cards:${cardId}`);
  await page.getByRole("button", { name: "Explain", exact: true }).click();
  await expect(page.getByText(/Decisions: [1-9]\d*, over records/)).toBeVisible({ timeout: SETTLE });
  await pause(page);
  await shot(page, "24-ops-decisions");
  await page.mouse.wheel(0, 500);
  await pause(page);
}
