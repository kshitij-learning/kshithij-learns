// The Identity Platform client (Firebase Auth SDK). Excluded from unit coverage: it only
// wires the SDK, and the sign-in itself is proven by the Playwright run against dev.
import { getApps, initializeApp } from "firebase/app";
import { type Auth, getAuth } from "firebase/auth";

import type { PublicConfig } from "@/lib/config";

let cached: Auth | null = null;

export function authFor(config: PublicConfig): Auth | null {
  if (!config.firebaseApiKey || !config.firebaseProject) return null;
  if (cached) return cached;
  const app =
    getApps()[0] ??
    initializeApp({
      apiKey: config.firebaseApiKey,
      authDomain: `${config.firebaseProject}.firebaseapp.com`,
      projectId: config.firebaseProject,
    });
  cached = getAuth(app);
  // Test numbers need no reCAPTCHA; publicConfig never sets this in prod.
  cached.settings.appVerificationDisabledForTesting = config.testNumbersOnly;
  return cached;
}
