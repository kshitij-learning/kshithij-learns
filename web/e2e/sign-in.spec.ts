import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, type Page, test } from "@playwright/test";

// B40 and B42 exits against dev: sign in with the test number, then play the student loop
// on the fixture. The number and its code come from Secret Manager (kshitij-dev-test-phone)
// through the environment, never git. The account keeps its history in dev, so nothing here
// depends on which question comes first: each question is read and answered on purpose.
const phone = process.env.KSHITIJ_TEST_PHONE ?? "";
const code = process.env.KSHITIJ_TEST_CODE ?? "";
// Dev scales to zero, so the first request after sign-in may wait for an API cold start.
const SETTLE = 20_000;
// The fixture itself says which option is right and which shows a misconception, so the
// test never assumes a letter (fixture v2 spreads the keys across A-D).
type Spec = {
  questions: {
    question_id: string;
    type: string;
    correct_answer: string;
    options?: { label: string; diagnosis?: { type: string } }[];
  }[];
};
const spec = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../src/kshitij/content/fixtures/functions_domain.json", import.meta.url)), "utf8"),
) as Spec;
const RIGHT = new Map(spec.questions.map((q) => [q.question_id, q.correct_answer]));
const MISCONCEPTION = new Map(
  spec.questions.flatMap((q) => {
    const label = (q.options ?? []).find((o) => o.diagnosis?.type === "misconception")?.label;
    return label ? [[q.question_id, label] as const] : [];
  }),
);
const WRONG = new Map(
  spec.questions.flatMap((q) => {
    const label = (q.options ?? []).find((o) => o.diagnosis)?.label;
    return label ? [[q.question_id, label] as const] : [];
  }),
);
const pick = (page: Page, label: string) => page.getByRole("radio", { name: new RegExp(`^${label}\\.`) }).check();

test.skip(!phone || !code, "KSHITIJ_TEST_PHONE and KSHITIJ_TEST_CODE are not set");
test.describe.configure({ mode: "serial" });

let shot = 0;
async function snap(page: Page, name: string) {
  shot += 1;
  await page.screenshot({ path: `test-results/${String(shot).padStart(2, "0")}-${name}.png`, fullPage: true });
}

async function signIn(page: Page) {
  await page.goto("/sign-in");
  await page.getByLabel("Phone number").fill(phone);
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel(/Code sent to/).fill(code);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/app$/, { timeout: SETTLE });
}

async function served(page: Page) {
  const box = page.locator("[data-question-id]");
  await expect(box).toBeVisible({ timeout: SETTLE });
  return {
    id: (await box.getAttribute("data-question-id")) ?? "",
    numeric: (await box.getAttribute("data-question-type")) === "numeric",
  };
}

async function next(page: Page) {
  await page.getByRole("button", { name: "Next question" }).click();
}

test("a signed-out visitor is sent to sign in", async ({ page }) => {
  await page.goto("/app");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fapp$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("the student loop on fixture content", async ({ page }) => {
  test.setTimeout(240_000);
  await signIn(page);

  // Topics, with the fixture banner.
  await expect(page.getByRole("heading", { name: "Choose a topic" })).toBeVisible({ timeout: SETTLE });
  await expect(page.getByRole("status").filter({ hasText: "Practice content (fixture)" })).toBeVisible();
  await snap(page, "topics");
  const domain = page.getByRole("listitem").filter({ hasText: "Domain of a function" });
  await domain.getByRole("link", { name: "Practise" }).click();

  // A wrong answer with a misconception card, its provenance, and its probe moving the gap.
  let q = await served(page);
  for (let i = 0; !MISCONCEPTION.has(q.id); i += 1) {
    expect(i).toBeLessThan(10);
    if (q.numeric) await page.getByLabel("Your answer (a number)").fill(RIGHT.get(q.id) ?? "0");
    else await pick(page, RIGHT.get(q.id) ?? "A");
    await page.getByRole("button", { name: "Submit" }).click();
    await next(page);
    q = await served(page);
  }
  await pick(page, MISCONCEPTION.get(q.id) ?? "A");
  await page.getByRole("button", { name: "Submit" }).click();
  const card = page.getByRole("region", { name: "Report card" });
  await expect(card).toHaveAttribute("data-card-type", "misconception");
  await expect(card.getByText("The belief behind it")).toBeVisible();
  await expect(card.locator(".katex").first()).toBeVisible();
  await card.getByText("Why am I seeing this?").click();
  await expect(card.getByText(/practice fixture/)).toBeVisible();
  await snap(page, "misconception-card");
  const probe = page.getByLabel("Probe");
  await probe.getByRole("radio").first().check();
  await probe.getByRole("button", { name: "Check" }).click();
  await expect(probe.getByRole("status")).toContainText(/%.*→.*%/);
  await snap(page, "probe");

  // One right answer and one numeric answer, whichever comes first.
  let right = false;
  let numeric = false;
  for (let i = 0; !(right && numeric); i += 1) {
    expect(i).toBeLessThan(12);
    await next(page);
    q = await served(page);
    if (q.numeric && !numeric) {
      await page.getByLabel("Your answer (a number)").fill("0");
      await page.getByRole("button", { name: "Submit" }).click();
      await expect(page.getByRole("region", { name: "Report card" })).toHaveAttribute(
        "data-card-type",
        "concept_fallback",
      );
      await snap(page, "numeric");
      numeric = true;
    } else if (!q.numeric && !right) {
      await pick(page, RIGHT.get(q.id) ?? "A");
      await page.getByRole("button", { name: "Submit" }).click();
      await expect(page.getByText(/^Correct/)).toBeVisible();
      await snap(page, "right-answer");
      right = true;
    } else {
      if (q.numeric) await page.getByLabel("Your answer (a number)").fill(RIGHT.get(q.id) ?? "0");
      else await pick(page, RIGHT.get(q.id) ?? "A");
      await page.getByRole("button", { name: "Submit" }).click();
    }
  }

  // Progress shows the gap profile.
  await page.getByRole("navigation", { name: "Student" }).getByRole("link", { name: "Progress" }).click();
  await expect(page.getByRole("meter", { name: /Domain of a function/ })).toBeVisible({ timeout: SETTLE });
  await snap(page, "progress");

  // A five-question chapter test: no marks while open, then the score and every card.
  await page.getByRole("navigation", { name: "Student" }).getByRole("link", { name: "Topics" }).click();
  await page.getByLabel("Chapter test size").selectOption("5");
  await page.getByRole("listitem").filter({ hasText: /^Functions/ }).getByRole("button", { name: "Chapter test" }).click();
  await expect(page).toHaveURL(/\/app\/test\//, { timeout: SETTLE });
  for (let i = 0; i < 5; i += 1) {
    q = await served(page);
    if (q.numeric) await page.getByLabel("Your answer (a number)").fill(RIGHT.get(q.id) ?? "0");
    else await pick(page, (i % 2 ? WRONG.get(q.id) : RIGHT.get(q.id)) ?? "A");
    await page.getByRole("button", { name: "Submit" }).click();
    await expect(page.locator(`[data-question-id="${q.id}"]`)).toHaveCount(0);
  }
  await expect(page.getByText("All questions answered.")).toBeVisible();
  await snap(page, "test-answered");
  await page.getByRole("button", { name: "Finish test" }).click();
  await expect(page.getByRole("status").filter({ hasText: /You got \d of 5 right/ })).toBeVisible();
  await snap(page, "test-finished");

  // A report reopened from the finished test.
  await page.getByRole("link", { name: "open report" }).first().click();
  await expect(page).toHaveURL(/\/app\/report\/\d+$/);
  await expect(page.getByRole("status").filter({ hasText: /Correct|Not quite/ })).toBeVisible({ timeout: SETTLE });
  await snap(page, "report");

  // The Studio is refused to a student, and sign-out works.
  await page.goto("/studio");
  await expect(page).toHaveURL(/\/app$/, { timeout: SETTLE });
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in/);
});

test("the tutor answers in the panel, keeps the conversation, and restores it", async ({ page }) => {
  test.setTimeout(120_000);
  await signIn(page);
  await page.getByRole("button", { name: "Ask the tutor" }).click();
  const panel = page.getByRole("dialog", { name: "Tutor" });
  await expect(panel).toBeVisible();

  // The live model may answer or decline; either way the stream must finish without an error.
  await panel.getByLabel("Your question").fill("Why was my last answer wrong?");
  await panel.getByRole("button", { name: "Send" }).click();
  const first = panel.getByTestId("tutor-turn").first();
  await expect(first).toBeVisible();
  await expect(first.getByLabel("What the tutor is doing")).toHaveCount(0, { timeout: SETTLE + 20_000 });
  await expect(first).not.toBeEmpty();
  await expect(first.getByRole("alert")).toHaveCount(0);
  const sources = first.getByRole("list", { name: "Sources" });
  if (await sources.count()) {
    await expect(sources.getByRole("listitem").first()).toBeVisible();
  }
  await snap(page, "tutor-answer");

  await panel.getByLabel("Your question").fill("And how do I fix it?");
  await panel.getByRole("button", { name: "Send" }).click();
  await expect(panel.getByTestId("tutor-turn")).toHaveCount(2, { timeout: SETTLE + 20_000 });
  await expect(panel.getByRole("button", { name: "Send" })).toBeVisible({ timeout: SETTLE + 20_000 });

  await page.reload();
  await page.getByRole("button", { name: "Ask the tutor" }).click();
  await expect(page.getByRole("dialog", { name: "Tutor" }).getByText("And how do I fix it?")).toBeVisible({
    timeout: SETTLE,
  });
  await snap(page, "tutor-restored");

  // Locally the chat service allows only a few messages a day, so its limit can be shown.
  if (process.env.KSHITIJ_E2E_TUTOR_LIMIT) {
    const again = page.getByRole("dialog", { name: "Tutor" });
    for (let i = 0; i < 2; i += 1) {
      await again.getByLabel("Your question").fill(`One more ${i}`);
      await again.getByRole("button", { name: "Send" }).click();
      await expect(again.getByRole("button", { name: "Send" })).toBeVisible({ timeout: SETTLE });
    }
    await expect(again.locator('[data-outcome="limit"]')).toContainText("today's limit");
    await snap(page, "tutor-limit");
  }
});
