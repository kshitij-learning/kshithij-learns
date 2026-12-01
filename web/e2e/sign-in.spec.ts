import { expect, test } from "@playwright/test";

// B40 exit: sign in to dev Identity Platform with the test phone number. The number and its
// code come from Secret Manager (kshitij-dev-test-phone) through the environment, never git.
// KSHITIJ_EXPECT says where the account should land: "no-access" before it is given the
// student role, "app" after.
const phone = process.env.KSHITIJ_TEST_PHONE ?? "";
const code = process.env.KSHITIJ_TEST_CODE ?? "";
const expectArea = process.env.KSHITIJ_EXPECT ?? "app";
// Dev scales to zero, so the first /v1/me after sign-in may wait for an API cold start.
const SETTLE = 20_000;

test.skip(!phone || !code, "KSHITIJ_TEST_PHONE and KSHITIJ_TEST_CODE are not set");

test("a signed-out visitor is sent to sign in", async ({ page }) => {
  await page.goto("/app");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fapp$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("sign in with the test number lands in the right area", async ({ page }) => {
  await page.goto("/sign-in");
  await page.getByLabel("Phone number").fill(phone);
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel(/Code sent to/).fill(code);
  await page.getByRole("button", { name: "Sign in" }).click();

  if (expectArea === "no-access") {
    await expect(page).toHaveURL(/\/no-access$/, { timeout: SETTLE });
    await expect(page.getByTestId("uid")).not.toBeEmpty();
    console.log(`signed in; account id ${await page.getByTestId("uid").textContent()}`);
    await page.screenshot({ path: "test-results/no-access.png", fullPage: true });
    return;
  }

  await expect(page).toHaveURL(/\/app$/, { timeout: SETTLE });
  await expect(page.getByText(/Signed in as a student \(roles: student/)).toBeVisible();
  await expect(page.getByRole("status")).toContainText("Practice content (fixture)");
  const question = page.getByTestId("question");
  await expect(question).toBeVisible();
  await expect(question.locator(".katex").first()).toBeVisible();
  await page.screenshot({ path: "test-results/app.png", fullPage: true });

  // Studio and Ops are refused to a student: sent back to /app.
  await page.goto("/studio");
  await expect(page).toHaveURL(/\/app$/);

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in/);
});
