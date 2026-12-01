import { GET as health } from "@/app/api/health/route";
import { GET } from "@/app/api/v1/[...path]/route";

describe("routes", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("answers the startup probe", async () => {
    expect(await health().json()).toEqual({ status: "ok" });
  });

  it("proxies /api/v1/* to the configured API", async () => {
    vi.stubEnv("KSHITIJ_API_URL", "https://api.example");
    const fetchMock = vi.fn(async () => Response.json({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET(new Request("https://web/api/v1/me"), {
      params: Promise.resolve({ path: ["me"] }),
    });

    expect(response.status).toBe(200);
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe("https://api.example/v1/me");
  });
});
