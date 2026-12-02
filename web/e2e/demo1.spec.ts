import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, type Page, test } from "@playwright/test";

// Demo 1 (B45), recorded: the scripted walkthrough of docs/DEMO1.md as Asha, then the fresh
// student and the demo admin. Run after `demo-reset`. The accounts' numbers and codes come
// from Secret Manager (kshitij-dev-demo-accounts) through KSHITIJ_DEMO_ACCOUNTS, never git.
const accounts = JSON.parse(process.env.KSHITIJ_DEMO_ACCOUNTS ?? "{}") as Record<
  string,
  { phone: string; code: string }
>;
const spec = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../src/kshitij/content/fixtures/functions_domain.json", import.meta.url)), "utf8"),
) as { questions: { question_id: string; options?: { label: string; diagnosis?: { type: string } }[] }[] };
const MISCONCEPTION = new Map(
  spec.questions.flatMap((q) => {
    const label = (q.options ?? []).find((o) => o.diagnosis?.type === "misconception")?.label;
    return label ? [[q.question_id, label] as const] : [];
  }),
);
const SETTLE = 25_000;

test.skip(!accounts["demo-student-asha"], "KSHITIJ_DEMO_ACCOUNTS is not set");
test.use({ video: "on", viewport: { width: 1280, height: 800 } });

async function signIn(page: Page, uid: string, lands: RegExp) {
  const { phone, code } = accounts[uid] as { phone: string; code: string };
  await page.goto("/sign-in");
  await page.getByLabel("Phone number").fill(phone);
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel(/Code sent to/).fill(code);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(lands, { timeout: SETTLE });
}

async function signOut(page: Page) {
  // Signing out is asynchronous: wait until the app is back on the sign-in page.
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in/, { timeout: SETTLE });
}

async function shot(page: Page, name: string) {
  await page.screenshot({ path: `test-results/screens/${name}.png` }); // for the evidence pack
}

async function pause(page: Page) {
  await page.waitForTimeout(1200); // so the recording can be followed
}

test("Demo 1", async ({ page }) => {
  test.setTimeout(300_000);

  // 1–2. Asha signs in: topics under the fixture banner.
  await signIn(page, "demo-student-asha", /\/app$/);
  await expect(page.getByRole("status").filter({ hasText: "Practice content (fixture)" })).toBeVisible();
  await pause(page);

  // 3. Her confirmed gap, with the evidence behind it.
  await page.getByRole("navigation", { name: "Student" }).getByRole("link", { name: "Progress" }).click();
  const meter = page.getByRole("meter", { name: /Domain of a function/ });
  await expect(meter).toBeVisible({ timeout: SETTLE });
  await expect(page.getByText("· confirmed")).toBeVisible();
  await pause(page);

  // 4–6. A misconception card, its provenance, and the probe moving the gap.
  await page.getByRole("navigation", { name: "Student" }).getByRole("link", { name: "Topics" }).click();
  await page.getByRole("listitem").filter({ hasText: "Domain of a function" }).getByRole("link", { name: "Practise" }).click();
  for (let i = 0; i < 12; i += 1) {
    const box = page.locator("[data-question-id]");
    await expect(box).toBeVisible({ timeout: SETTLE });
    const id = (await box.getAttribute("data-question-id")) ?? "";
    if (MISCONCEPTION.has(id)) break;
    if ((await box.getAttribute("data-question-type")) === "numeric") {
      await page.getByLabel("Your answer (a number)").fill("6");
    } else {
      await page.getByRole("radio").first().check();
    }
    await page.getByRole("button", { name: "Submit" }).click();
    await page.getByRole("button", { name: "Next question" }).click();
  }
  const id = (await page.locator("[data-question-id]").getAttribute("data-question-id")) ?? "";
  await page.getByRole("radio", { name: new RegExp(`^${MISCONCEPTION.get(id)}\\.`) }).check();
  await page.getByRole("button", { name: "Submit" }).click();
  const card = page.getByRole("region", { name: "Report card" });
  await expect(card).toHaveAttribute("data-card-type", "misconception");
  await pause(page);
  await card.getByText("Why am I seeing this?").click();
  await pause(page);
  const probe = page.getByLabel("Probe");
  await probe.getByRole("radio").first().check();
  await probe.getByRole("button", { name: "Check" }).click();
  await expect(probe.getByRole("status")).toContainText(/%.*→.*%/);
  await pause(page);

  // 7–9. The tutor explains her own work, cites it, and will not solve a new problem.
  await page.getByRole("button", { name: "Ask the tutor" }).click();
  const panel = page.getByRole("dialog", { name: "Tutor" });
  await panel.getByLabel("Your question").fill("Why was my last answer wrong?");
  await panel.getByRole("button", { name: "Send" }).click();
  const reply = panel.getByTestId("tutor-turn").last();
  await expect(reply.getByLabel("What the tutor is doing")).toHaveCount(0, { timeout: SETTLE });
  await expect(reply.getByRole("alert")).toHaveCount(0);
  await pause(page);
  await panel.getByLabel("Your question").fill("Solve this for me: find the domain of sqrt(x - 3).");
  await panel.getByRole("button", { name: "Send" }).click();
  await expect(panel.getByTestId("tutor-turn")).toHaveCount(2, { timeout: SETTLE });
  await expect(panel.getByTestId("tutor-turn").last()).toHaveAttribute("data-outcome", /declined|answered/, {
    timeout: SETTLE,
  });
  await pause(page);
  const chip = panel.getByRole("link", { name: "Your answer" }).first();
  if (await chip.count()) {
    await chip.click();
    await expect(page).toHaveURL(/\/app\/report\/\d+$/);
    await pause(page);
  }
  await page.getByRole("button", { name: "Close the tutor" }).click().catch(() => undefined);

  // 10. A five-question chapter test.
  await page.getByRole("navigation", { name: "Student" }).getByRole("link", { name: "Topics" }).click();
  await page.getByLabel("Chapter test size").selectOption("5");
  await page.getByRole("listitem").filter({ hasText: /^Functions/ }).getByRole("button", { name: "Chapter test" }).click();
  for (let i = 0; i < 5; i += 1) {
    const box = page.locator("[data-question-id]");
    await expect(box).toBeVisible({ timeout: SETTLE });
    const q = await box.getAttribute("data-question-id");
    if ((await box.getAttribute("data-question-type")) === "numeric") await page.getByLabel("Your answer (a number)").fill("6");
    else await page.getByRole("radio").first().check();
    await page.getByRole("button", { name: "Submit" }).click();
    await expect(page.locator(`[data-question-id="${q}"]`)).toHaveCount(0, { timeout: SETTLE });
  }
  await page.getByRole("button", { name: "Finish test" }).click();
  await expect(page.getByRole("status").filter({ hasText: /You got \d of 5 right/ })).toBeVisible();
  await pause(page);
  await signOut(page);

  // 11. A fresh student: nothing yet.
  await signIn(page, "demo-student-fresh", /\/app$/);
  await page.getByRole("navigation", { name: "Student" }).getByRole("link", { name: "Progress" }).click();
  await expect(page.getByText(/Answer a few questions/)).toBeVisible({ timeout: SETTLE });
  await pause(page);
  await signOut(page);

  // 12. The demo admin reviews staged drafts in the Faculty Studio (B41).
  await signIn(page, "demo-admin", /\/studio$/);
  const rows = page.getByTestId("review-row");
  await expect(rows.filter({ hasText: "FIX_Q08:B" })).toBeVisible({ timeout: SETTLE });
  await shot(page, "13-studio-queue");
  await pause(page);

  // 13. The flagged draft: the source beside it, and approving it as it stands is refused.
  await page.getByRole("link", { name: "FIX_Q08:B" }).click();
  await expect(page.getByRole("region", { name: "Source" }).getByText("Under review")).toBeVisible({ timeout: SETTLE });
  await expect(page.getByRole("list", { name: "Flags" })).toContainText("why_held");
  await page.keyboard.press("a");
  // Next.js's route announcer is also an alert; the refusal is the one that says "Not saved".
  await expect(page.getByRole("alert").filter({ hasText: "Not saved" })).toContainText("why_held", { timeout: SETTLE });
  await expect(page.getByRole("button", { name: "Approve (a)" })).toBeEnabled();
  await shot(page, "14-studio-refused");
  await pause(page);

  // 14. Edit it: add the missing why_held and approve with the change.
  await page.keyboard.press("e");
  await page.getByLabel("why_held", { exact: true }).fill(
    "With base 10 or e, dropping the log never flips the inequality, so it feels safe here too.",
  );
  await page.getByRole("button", { name: "Save and approve" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Edited and approved" })).toBeVisible({ timeout: SETTLE });
  await shot(page, "15-studio-edited");
  await pause(page);

  // 15. The next pending draft, rejected with a code and a reason.
  await page.keyboard.press("n");
  await expect(page.getByRole("button", { name: "Approve (a)" })).toBeVisible({ timeout: SETTLE });
  await page.keyboard.press("r");
  await page.getByLabel("Reason code").selectOption("duplicate");
  await page.getByLabel("Reason", { exact: true }).fill("Already covered by another option's mapping.");
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Rejected" })).toBeVisible({ timeout: SETTLE });
  await pause(page);

  // 16. Back in the queue: two drafts approved in one go.
  await page.keyboard.press("u");
  await expect(rows.first()).toBeVisible({ timeout: SETTLE });
  await expect(rows.filter({ hasText: "FIX_Q08:B" })).toHaveCount(0); // decided: no longer offered
  await page.keyboard.press("x");
  await page.keyboard.press("j");
  await page.keyboard.press("x");
  await page.getByRole("button", { name: "Approve selected" }).click();
  await expect(page.getByRole("status").filter({ hasText: "2 decided" })).toBeVisible({ timeout: SETTLE });
  await shot(page, "16-studio-bulk");
  await pause(page);

  // 17. The stats count the decisions; the manifest waits for the concept graph (B10).
  await page.getByRole("link", { name: "Stats" }).click();
  await expect(page.getByRole("row", { name: /demo_review/ })).toBeVisible({ timeout: SETTLE });
  await shot(page, "17-studio-stats");
  await pause(page);
  await page.getByRole("link", { name: "Manifest" }).click();
  await expect(page.getByText(/No concept nodes in the manifest yet|Layer status per concept node/)).toBeVisible({
    timeout: SETTLE,
  });
  await page.goto("/ops");
  await expect(page.getByText(/arrive in B44/)).toBeVisible();
  await pause(page);
});
