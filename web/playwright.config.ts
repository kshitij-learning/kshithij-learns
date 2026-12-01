import { defineConfig } from "@playwright/test";

// B40 exit, locally: sign in to dev Identity Platform with the test number against
// localhost. KSHITIJ_TEST_PHONE and KSHITIJ_TEST_CODE come from Secret Manager, never git.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  reporter: [["list"]],
  use: { baseURL: process.env.KSHITIJ_WEB_URL ?? "http://localhost:3000", screenshot: "on" },
});
