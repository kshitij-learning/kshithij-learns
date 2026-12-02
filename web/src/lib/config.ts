// What the browser needs to sign in, read from the server's environment at request time
// (B40 decision 2), so one image serves dev, staging and prod.

export type PublicConfig = {
  firebaseApiKey: string | null;
  firebaseProject: string | null;
  // Dev and staging sign in with Identity Platform test numbers only, without reCAPTCHA (D8).
  testNumbersOnly: boolean;
  environment: string;
  // The topic the student shell shows a first question from, until B42's topic picker.
  shellTopic: string;
  // B43: the tutor is offered only where the chat service is configured.
  tutorEnabled: boolean;
};

type Env = Record<string, string | undefined>;

export function publicConfig(env: Env = process.env): PublicConfig {
  const environment = env.KSHITIJ_DEPLOY_ENVIRONMENT ?? "local";
  return {
    firebaseApiKey: env.KSHITIJ_FIREBASE_API_KEY || null,
    firebaseProject: env.KSHITIJ_FIREBASE_PROJECT || null,
    // Never in prod, whatever the variable says.
    testNumbersOnly: environment !== "prod" && env.KSHITIJ_AUTH_TEST_NUMBERS === "true",
    environment,
    shellTopic: env.KSHITIJ_SHELL_TOPIC || "FIX.MAT.FUNC",
    tutorEnabled: Boolean(env.KSHITIJ_CHAT_URL),
  };
}

/** Where a /v1 path goes: the tutor's routes to the chat service (B32 bulkhead), the rest to
 * the API. Without a chat service the tutor's routes go to the API, which answers 404. */
export function upstream(path: readonly string[], env: Env = process.env): string {
  const chat = env.KSHITIJ_CHAT_URL;
  return path[0] === "tutor" && chat ? chat.replace(/\/+$/, "") : apiUrl(env);
}

export function apiUrl(env: Env = process.env): string {
  const url = env.KSHITIJ_API_URL;
  if (!url) throw new Error("KSHITIJ_API_URL is not set");
  return url.replace(/\/+$/, "");
}
