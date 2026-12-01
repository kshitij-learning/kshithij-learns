import { ApiFailure, idempotencyKey, message, unwrap, withRetry } from "@/lib/errors";

const res = (status: number) => new Response(null, { status });

describe("unwrap", () => {
  it("returns data on success", async () => {
    const out = await unwrap(Promise.resolve({ data: { a: 1 }, response: res(200) }));
    expect(out.data).toEqual({ a: 1 });
  });

  it("raises the API's code and detail", async () => {
    const call = Promise.resolve({ error: { code: "already_answered", detail: "done" }, response: res(409) });
    await expect(unwrap(call)).rejects.toMatchObject({ status: 409, code: "already_answered", message: "done" });
  });

  it("names a bodiless failure by its status, and a thrown fetch as offline", async () => {
    await expect(unwrap(Promise.resolve({ response: res(500) }))).rejects.toMatchObject({ code: "http_500" });
    const failure = await unwrap(Promise.reject(new TypeError("fetch failed"))).catch((e: ApiFailure) => e);
    expect(failure).toBeInstanceOf(ApiFailure);
    expect((failure as ApiFailure).network).toBe(true);
  });
});

describe("message", () => {
  it.each([
    ["offline", 0, "offline"],
    ["already_answered", 409, "already answered"],
    ["test_finished", 409, "finished"],
    ["test_not_finished", 409, "Finish the chapter test"],
    ["no_content", 503, "no practice content"],
    ["no_questions", 404, "no questions"],
    ["whatever", 401, "Sign in again"],
    ["whatever", 403, "can't open"],
    ["whatever", 502, "on our side"],
    ["whatever", 418, "Something went wrong"],
  ])("%s (%i) reads plainly", (code, status, words) => {
    expect(message(new ApiFailure(status, code))).toContain(words);
  });

  it("covers errors that are not API failures", () => {
    expect(message(new Error("x"))).toBe("Something went wrong. Try again.");
  });
});

describe("withRetry", () => {
  const wait = vi.fn(async () => {});

  it("retries a dropped connection with the same call, then succeeds", async () => {
    const send = vi.fn().mockRejectedValueOnce(new ApiFailure(0, "offline")).mockResolvedValueOnce("ok");
    await expect(withRetry(send, 3, wait)).resolves.toBe("ok");
    expect(send).toHaveBeenCalledTimes(2);
  });

  it("does not retry an answer from the server, and gives up after its attempts", async () => {
    const refused = vi.fn().mockRejectedValue(new ApiFailure(409, "already_answered"));
    await expect(withRetry(refused, 3, wait)).rejects.toMatchObject({ code: "already_answered" });
    expect(refused).toHaveBeenCalledTimes(1);
    const down = vi.fn().mockRejectedValue(new ApiFailure(0, "offline"));
    await expect(withRetry(down, 3, wait)).rejects.toMatchObject({ code: "offline" });
    expect(down).toHaveBeenCalledTimes(3);
  });

  it("makes a fresh key each time", () => {
    expect(idempotencyKey()).not.toBe(idempotencyKey());
  });
});
