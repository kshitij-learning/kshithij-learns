import { forward, pick, targetUrl } from "@/lib/proxy";

describe("targetUrl", () => {
  it("joins the API, the path and the query, encoding each segment once", () => {
    expect(targetUrl("https://api", ["practice", "next"], "?concept_id=FIX.MAT")).toBe(
      "https://api/v1/practice/next?concept_id=FIX.MAT",
    );
    expect(targetUrl("https://api", ["a b", "..%2Fx"], "")).toBe("https://api/v1/a%20b/..%2Fx");
  });
});

describe("a path that climbs out of /v1", () => {
  it.each([[["..", "mcp"]], [["%2e%2e", "readyz"]], [["runs", "."]]])("is not forwarded: %j", async (path) => {
    const send = vi.fn();
    const answer = await forward(new Request("https://web/api/v1/x"), "https://api", path, send);
    expect(answer.status).toBe(404);
    expect(send).not.toHaveBeenCalled();
  });
});

describe("pick", () => {
  it("copies only the named headers", () => {
    const out = pick(new Headers({ authorization: "Bearer t", cookie: "s=1" }), ["authorization"]);
    expect([...out.keys()]).toEqual(["authorization"]);
  });
});

describe("forward", () => {
  it("forwards the method, body and allowed headers, and returns the API's answer", async () => {
    const send = vi.fn(async () =>
      new Response('{"answer_id":1}', {
        status: 201,
        headers: { "content-type": "application/json", "x-content-version": "fixture-v1", "set-cookie": "x=1" },
      }),
    );
    const request = new Request("https://web/api/v1/answers?x=1", {
      method: "POST",
      body: '{"question_id":"Q"}',
      headers: {
        authorization: "Bearer t",
        "idempotency-key": "k",
        "content-type": "application/json",
        cookie: "session=secret",
      },
    });

    const response = await forward(request, "https://api", ["answers"], send);

    const [url, init] = send.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api/v1/answers?x=1");
    expect(init.method).toBe("POST");
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe('{"question_id":"Q"}');
    const sent = init.headers as Headers;
    expect(sent.get("authorization")).toBe("Bearer t");
    expect(sent.get("idempotency-key")).toBe("k");
    expect(sent.get("cookie")).toBeNull();
    expect(response.status).toBe(201);
    expect(response.headers.get("x-content-version")).toBe("fixture-v1");
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(await response.json()).toEqual({ answer_id: 1 });
  });

  it("sends no body on GET", async () => {
    const send = vi.fn(async () => new Response(null, { status: 204 }));
    await forward(new Request("https://web/api/v1/me"), "https://api", ["me"], send);
    expect((send.mock.calls[0] as unknown as [string, RequestInit])[1].body).toBeUndefined();
  });

  it("answers 502 when the API cannot be reached", async () => {
    const send = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });
    const response = await forward(new Request("https://web/api/v1/me"), "https://api", ["me"], send);
    expect(response.status).toBe(502);
    expect(await response.json()).toMatchObject({ code: "api_unreachable" });
  });
});
