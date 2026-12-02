import { apiUrl, publicConfig, upstream } from "@/lib/config";

describe("publicConfig", () => {
  it("reads the environment", () => {
    expect(
      publicConfig({
        KSHITIJ_FIREBASE_API_KEY: "key",
        KSHITIJ_FIREBASE_PROJECT: "proj",
        KSHITIJ_AUTH_TEST_NUMBERS: "true",
        KSHITIJ_DEPLOY_ENVIRONMENT: "dev",
        KSHITIJ_SHELL_TOPIC: "MAT.X",
      }),
    ).toEqual({
      firebaseApiKey: "key",
      firebaseProject: "proj",
      testNumbersOnly: true,
      environment: "dev",
      shellTopic: "MAT.X",
      tutorEnabled: false,
    });
  });

  it("has safe defaults, and never allows test numbers only in prod", () => {
    expect(publicConfig({})).toMatchObject({
      firebaseApiKey: null,
      firebaseProject: null,
      testNumbersOnly: false,
      environment: "local",
      shellTopic: "FIX.MAT.FUNC",
    });
    expect(
      publicConfig({ KSHITIJ_AUTH_TEST_NUMBERS: "true", KSHITIJ_DEPLOY_ENVIRONMENT: "prod" }).testNumbersOnly,
    ).toBe(false);
  });
});

describe("apiUrl", () => {
  it("drops a trailing slash and requires a value", () => {
    expect(apiUrl({ KSHITIJ_API_URL: "https://api/" })).toBe("https://api");
    expect(() => apiUrl({})).toThrow("KSHITIJ_API_URL");
  });
});

describe("upstream", () => {
  it("sends the tutor's routes to the chat service and the rest to the API", () => {
    const env = { KSHITIJ_API_URL: "https://api", KSHITIJ_CHAT_URL: "https://chat/" };
    expect(upstream(["tutor", "messages"], env)).toBe("https://chat");
    expect(upstream(["practice", "next"], env)).toBe("https://api");
    expect(upstream(["tutor", "messages"], { KSHITIJ_API_URL: "https://api" })).toBe("https://api");
    expect(publicConfig(env).tutorEnabled).toBe(true);
  });
});
