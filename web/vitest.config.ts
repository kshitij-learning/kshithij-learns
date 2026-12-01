import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./vitest.setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    coverage: {
      provider: "v8",
      include: ["src/lib/**", "src/components/**", "src/app/api/**"],
      // firebase.ts and Providers.tsx only wire the Firebase SDK; the Playwright sign-in proves them.
      exclude: ["src/lib/api-types.ts", "src/lib/firebase.ts", "src/components/Providers.tsx", "**/*.test.*"],
      thresholds: { lines: 85, branches: 85, functions: 85, statements: 85 },
    },
  },
});
