import { apiClient } from "@/lib/api";

describe("apiClient", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("calls the same-origin proxy with the signed-in token", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) =>
      Response.json({ user_id: "u", roles: ["student"], student_id: null }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const { data } = await apiClient(async () => "id-token", "https://web/api").GET("/v1/me");

    const request = fetchMock.mock.calls[0]?.[0] as Request;
    expect(request.url).toBe("https://web/api/v1/me");
    expect(request.headers.get("authorization")).toBe("Bearer id-token");
    expect(data?.roles).toEqual(["student"]);
  });

  it("sends no token when signed out", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    await apiClient(async () => null, "https://web/api").GET("/v1/me");

    expect((fetchMock.mock.calls[0]?.[0] as Request).headers.get("authorization")).toBeNull();
  });
});
