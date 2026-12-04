import { ApiFailure } from "@/lib/errors";
import {
  type Field,
  fieldsOf,
  flagText,
  isShortcut,
  type Item,
  nextPending,
  parseRaw,
  payloadOf,
  readFilters,
  same,
  sourceOf,
  studioMessage,
  writeFilters,
} from "@/lib/studio";

const item = (id: string, state = "pending") => ({ item_id: id, state }) as Item;

describe("filters in the URL", () => {
  it("reads the status, kind, subject and layer, defaulting to pending", () => {
    expect(readFilters(new URLSearchParams("state=bogus&kind=demo_review&subject=%20&layer=L5"))).toEqual({
      state: "pending",
      kind: "demo_review",
      layer: "L5",
    });
    expect(readFilters(new URLSearchParams("state=all")).state).toBe("all");
  });

  it("writes only what differs from the default", () => {
    expect(writeFilters({ state: "pending" })).toBe("");
    expect(writeFilters({ state: "rejected", subject: "Mathematics" })).toBe("?state=rejected&subject=Mathematics");
  });
});

describe("nextPending", () => {
  it("opens the next pending item in queue order, wrapping to the first", () => {
    const list = [item("a"), item("b", "approved"), item("c"), item("d")];
    expect(nextPending(list, "a")).toBe("c");
    expect(nextPending(list, "d")).toBe("a");
    expect(nextPending(list, "z")).toBe("a"); // the current item has left the list
    expect(nextPending([item("a")], "a")).toBeNull();
  });
});

describe("the edit form's fields", () => {
  const draft = { statement: "$x$", weight: 2, live: true, tags: ["a"], note: null };

  it("makes a field per key and builds the same payload back", () => {
    const fields = fieldsOf(draft);
    expect(fields.map((f) => f.kind)).toEqual(["text", "number", "boolean", "json", "json"]);
    expect(payloadOf(fields)).toEqual({ payload: draft });
    expect(same((payloadOf(fields) as { payload: object }).payload, draft)).toBe(true);
  });

  it("names the field that is not a number or not JSON", () => {
    const fields = fieldsOf(draft);
    expect(payloadOf(fields.map((f) => (f.name === "weight" ? ({ ...f, value: "two" } as Field) : f)))).toEqual({
      error: "weight: enter a number",
    });
    expect(payloadOf(fields.map((f) => (f.name === "tags" ? ({ ...f, value: "[" } as Field) : f)))).toEqual({
      error: "tags: this is not valid JSON",
    });
  });

  it("accepts only a JSON object as the raw draft", () => {
    expect(parseRaw('{"a": 1}')).toEqual({ payload: { a: 1 } });
    expect(parseRaw("[1]")).toEqual({ error: "The draft must be a JSON object" });
    expect(parseRaw("{")).toEqual({ error: "This is not valid JSON" });
  });
});

describe("sourceOf", () => {
  it("reads text, options and https images", () => {
    expect(sourceOf(null)).toEqual({ kind: "none" });
    expect(sourceOf({ kind: "text", text: "NCERT 2.1", title: "Ch 2" })).toEqual({ kind: "text", title: "Ch 2", text: "NCERT 2.1" });
    expect(sourceOf({ kind: "image", url: "https://storage.googleapis.com/p/1.png" })).toEqual({
      kind: "image",
      url: "https://storage.googleapis.com/p/1.png",
      alt: "Source page",
    });
    expect(
      sourceOf({ kind: "options", stem: "Q", options: [{ label: "A", text: "1" }, { bad: true }], highlight: "A" }),
    ).toEqual({ kind: "options", stem: "Q", options: [{ label: "A", text: "1" }], highlight: "A" });
  });

  it("reads a paper's pages, refusing an odd paper id or page list", () => {
    expect(sourceOf({ kind: "pages", title: "Physics", paper_id: "JEE_APR26_4S2", pages: [10, 11, "x", 0] })).toEqual({
      kind: "pages",
      title: "Physics",
      paperId: "JEE_APR26_4S2",
      pages: [10, 11],
    });
    for (const ref of [
      { kind: "pages", paper_id: "../x", pages: [1] },
      { kind: "pages", paper_id: "P", pages: [] },
      { kind: "pages", paper_id: "P", pages: "1" },
    ]) {
      expect(sourceOf(ref).kind).toBe("other");
    }
  });

  it("shows anything else as data, including an image that is not https", () => {
    const ref = { kind: "image", url: "javascript:alert(1)" };
    expect(sourceOf(ref)).toEqual({ kind: "other", value: ref });
  });
});

describe("messages and flags", () => {
  it("gives faculty the server's own words for refusals", () => {
    expect(studioMessage(new ApiFailure(422, "invalid_review", "why_held: a non-empty string is required"))).toBe(
      "why_held: a non-empty string is required",
    );
    expect(studioMessage(new ApiFailure(409, "review_conflict", "item x is already approved"))).toBe(
      "item x is already approved",
    );
    expect(studioMessage(new ApiFailure(403, "forbidden"))).toBe("Only faculty can approve, edit or reject.");
    expect(studioMessage(new ApiFailure(0, "offline"))).toMatch(/offline/);
  });

  it("reads a flag's message, code or text", () => {
    expect(flagText({ code: "c", message: "Add a why_held" })).toBe("Add a why_held");
    expect(flagText({ code: "c" })).toBe("c");
    expect(flagText("plain")).toBe("plain");
    expect(flagText(3)).toBe("3");
  });
});

describe("isShortcut", () => {
  const key = (k: string, target: Element | null, mods: Partial<KeyboardEvent> = {}) =>
    isShortcut({ key: k, ctrlKey: false, metaKey: false, altKey: false, target, ...mods } as KeyboardEvent);

  it("is off while typing and for the browser's own combinations", () => {
    document.body.innerHTML = '<input id="i"><textarea id="t"></textarea><button id="b"></button><div id="d"></div>';
    const $ = (id: string) => document.getElementById(id);
    expect(key("a", $("d"))).toBe(true);
    expect(key("a", $("i"))).toBe(false);
    expect(key("a", $("t"))).toBe(false);
    expect(key("a", $("d"), { metaKey: true })).toBe(false);
    expect(key("Enter", $("b"))).toBe(false); // the button's own click
    expect(key("a", $("b"))).toBe(true);
    expect(key("a", null)).toBe(true);
  });
});
