import { chip, chips, failureText, send, SseParser, TutorFailure, type TutorEvent } from "@/lib/tutor";

const sse = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

function streamOf(...chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c));
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

describe("SseParser", () => {
  it("joins events split across chunks and keeps their order", () => {
    const parser = new SseParser();
    const whole = sse("progress", { tool: "t", label: "Looking" }) + sse("answer", { text: "Hi" });
    const cut = 20;
    expect(parser.push(whole.slice(0, cut))).toEqual([]);
    expect(parser.push(whole.slice(cut)).map((e) => e.event)).toEqual(["progress", "answer"]);
  });

  it("skips malformed or empty events and accepts CRLF", () => {
    const parser = new SseParser();
    const events = parser.push("event: answer\r\ndata: {bad\r\n\r\n: comment\n\n" + sse("done", { outcome: "answered" }));
    expect(events).toEqual([{ event: "done", data: { outcome: "answered" } }]);
  });
});

describe("send", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("posts the message with the token and streams each event as it arrives", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) =>
      streamOf(
        sse("conversation", { conversation_id: "c1" }).slice(0, 10),
        sse("conversation", { conversation_id: "c1" }).slice(10) + sse("progress", { tool: "x", label: "Looking" }),
        sse("answer", { text: "Because." }) + sse("done", { outcome: "answered", message_id: 2 }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const seen: TutorEvent[] = [];

    await send("Why?", "c0", async () => "tok", (e) => seen.push(e), undefined, "https://web");

    expect(seen.map((e) => e.event)).toEqual(["conversation", "progress", "answer", "done"]);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("https://web/api/v1/tutor/messages");
    expect((init.headers as Record<string, string>).authorization).toBe("Bearer tok");
    expect(JSON.parse(init.body as string)).toEqual({ text: "Why?", conversation_id: "c0" });
  });

  it("raises a refusal with its code and never retries", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => Response.json({ code: "tutor_busy" }, { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    const failure = await send("x", null, async () => null, () => {}, undefined, "").catch((e) => e);
    expect(failure).toBeInstanceOf(TutorFailure);
    expect(failure.code).toBe("tutor_busy");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(JSON.parse((fetchMock.mock.calls[0] as [string, RequestInit])[1].body as string)).toEqual({ text: "x" });
  });

  it("names a dropped connection, and is silent when the student cancels", async () => {
    vi.stubGlobal("fetch", vi.fn(async (..._args: unknown[]) => { throw new TypeError("fetch failed"); }));
    expect((await send("x", null, async () => null, () => {}).catch((e) => e)).code).toBe("offline");

    const cancelled = new AbortController();
    cancelled.abort();
    await expect(send("x", null, async () => null, () => {}, cancelled.signal)).resolves.toBeUndefined();

    const broken = new ReadableStream<Uint8Array>({ pull(c) { c.error(new Error("reset")); } });
    vi.stubGlobal("fetch", vi.fn(async (..._args: unknown[]) => new Response(broken, { status: 200 })));
    expect((await send("x", null, async () => null, () => {}).catch((e) => e)).code).toBe("stream_broken");

    vi.stubGlobal("fetch", vi.fn(async (..._args: unknown[]) => new Response("oops", { status: 502 })));
    expect((await send("x", null, async () => null, () => {}).catch((e) => e)).code).toBe("http_502");
  });
});

describe("citations", () => {
  it.each([
    ["answer:12", "Your answer", "/app/report/12"],
    ["card:ab-1", "Your report card", null],
    ["gap:FIX.MAT.FUNC.DOMAIN", "Your gaps", "/app/progress"],
    ["concept:FIX.MAT.INEQ", "About this concept", "/app/practice/FIX.MAT.INEQ"],
    ["misconception:FIX.MIS.X", "A common mistake", null],
    ["probe:1", "Quick check", null],
    ["other:1", "Source", null],
  ])("%s reads as %s", (id, label, href) => {
    expect(chip(id)).toEqual({ id, label, href });
  });

  it("shows one chip per page", () => {
    expect(chips(["gap:A", "gap:B", "answer:1", "answer:1"]).map((c) => c.id)).toEqual(["gap:A", "answer:1"]);
  });
});

describe("messages", () => {
  it("explains caps and failures plainly", () => {
    expect(failureText(new TutorFailure(409, "tutor_busy"))).toContain("Wait");
    expect(failureText(new TutorFailure(401, "x"))).toContain("Sign in");
    expect(failureText(new TutorFailure(503, "x"))).toContain("isn't available");
    expect(failureText(new Error("x"))).toBe("Something went wrong. Try again.");
  });
});
