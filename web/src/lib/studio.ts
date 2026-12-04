// The Faculty Studio's logic (B41), kept apart from the screens so it is tested on its own:
// queue filters in the URL, the edit form's fields, source references, and messages.
import type { components } from "@/lib/api-types";
import { ApiFailure, message } from "@/lib/errors";

type S = components["schemas"];
export type Item = S["ItemOut"];
export type ItemDetail = S["ItemDetailOut"];
export type ItemAction = S["ActionOut"];
export type BulkOut = S["BulkOut"];
export type ManifestNode = S["ManifestNodeOut"];
export type Manifest = S["ManifestOut"];
export type Stats = S["StatsOut"];
export type RejectCode = NonNullable<S["RejectIn"]["reason_code"]>;

// --- filters --------------------------------------------------------------------------------

export const STATES = ["pending", "approved", "edited", "rejected", "all"] as const;
export type StateFilter = (typeof STATES)[number];
// `concept` is the topic filter (§13): a concept id, matched exactly.
export type Filters = { state: StateFilter; kind?: string; subject?: string; layer?: string; concept?: string };
const FREE = ["kind", "subject", "layer", "concept"] as const;

export function readFilters(params: URLSearchParams): Filters {
  const state = params.get("state");
  const out: Filters = { state: STATES.includes(state as StateFilter) ? (state as StateFilter) : "pending" };
  for (const key of FREE) {
    const value = params.get(key)?.trim();
    if (value) out[key] = value;
  }
  return out;
}

export function writeFilters(filters: Filters): string {
  const params = new URLSearchParams();
  if (filters.state !== "pending") params.set("state", filters.state);
  for (const key of FREE) if (filters[key]) params.set(key, filters[key] as string);
  const query = params.toString();
  return query ? `?${query}` : "";
}

/** The item to open after this one: the next pending item in queue order, else the first. */
export function nextPending(items: readonly Item[], current: string): string | null {
  const pending = items.filter((i) => i.state === "pending");
  const at = pending.findIndex((i) => i.item_id === current);
  const after = pending.slice(at + 1).find((i) => i.item_id !== current);
  return (after ?? pending.find((i) => i.item_id !== current))?.item_id ?? null;
}

// --- reject codes ---------------------------------------------------------------------------

export const REJECT_CODES: readonly { code: RejectCode; label: string }[] = [
  { code: "factually_wrong", label: "Factually wrong" },
  { code: "off_syllabus", label: "Off the syllabus" },
  { code: "wrong_concept", label: "Wrong concept" },
  { code: "source_mismatch", label: "Doesn't match the source" },
  { code: "duplicate", label: "Duplicate" },
  { code: "unclear_wording", label: "Unclear wording" },
  { code: "incomplete", label: "Incomplete" },
  { code: "other", label: "Other" },
];

// --- the edit form (B41 decision 2) -------------------------------------------------------

export type Field =
  | { name: string; kind: "text"; value: string }
  | { name: string; kind: "number"; value: string }
  | { name: string; kind: "boolean"; value: boolean }
  | { name: string; kind: "json"; value: string };

/** One field per top-level key of the draft; lists, objects and nulls are edited as JSON. */
export function fieldsOf(draft: Record<string, unknown>): Field[] {
  return Object.entries(draft).map(([name, value]): Field => {
    if (typeof value === "string") return { name, kind: "text", value };
    if (typeof value === "number") return { name, kind: "number", value: String(value) };
    if (typeof value === "boolean") return { name, kind: "boolean", value };
    return { name, kind: "json", value: JSON.stringify(value, null, 2) };
  });
}

export type Built = { payload: Record<string, unknown> } | { error: string };

export function payloadOf(fields: readonly Field[]): Built {
  const payload: Record<string, unknown> = {};
  for (const field of fields) {
    if (field.kind === "text" || field.kind === "boolean") payload[field.name] = field.value;
    else if (field.kind === "number") {
      const n = Number(field.value);
      if (field.value.trim() === "" || !Number.isFinite(n)) return { error: `${field.name}: enter a number` };
      payload[field.name] = n;
    } else {
      try {
        payload[field.name] = JSON.parse(field.value) as unknown;
      } catch {
        return { error: `${field.name}: this is not valid JSON` };
      }
    }
  }
  return { payload };
}

/** The whole draft as JSON, for the raw editor. */
export function parseRaw(text: string): Built {
  try {
    const value = JSON.parse(text) as unknown;
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      return { error: "The draft must be a JSON object" };
    }
    return { payload: value as Record<string, unknown> };
  } catch {
    return { error: "This is not valid JSON" };
  }
}

export function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

// --- the source beside the draft ----------------------------------------------------------

export type Source =
  | { kind: "text"; title?: string; text: string }
  | { kind: "image"; title?: string; url: string; alt: string }
  | { kind: "pages"; title?: string; paperId: string; pages: number[] }
  | { kind: "options"; title?: string; stem: string; options: { label: string; text: string }[]; highlight?: string }
  | { kind: "none" }
  | { kind: "other"; value: Record<string, unknown> };

const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);

/** What a producer said the draft came from. Page images arrive with B11/B12; only https
 * URLs are shown, so a stored reference can never load something else into the page. */
export function sourceOf(ref: Record<string, unknown> | null | undefined): Source {
  if (!ref) return { kind: "none" };
  const title = str(ref.title);
  const extra = title ? { title } : {};
  if (ref.kind === "text" && str(ref.text) !== undefined) return { kind: "text", ...extra, text: ref.text as string };
  if (ref.kind === "image" && str(ref.url)?.startsWith("https://")) {
    return { kind: "image", ...extra, url: ref.url as string, alt: str(ref.alt) ?? title ?? "Source page" };
  }
  if (ref.kind === "pages" && /^[A-Za-z0-9_]{1,40}$/.test(str(ref.paper_id) ?? "") && Array.isArray(ref.pages)) {
    const pages = (ref.pages as unknown[]).filter((p): p is number => Number.isInteger(p) && (p as number) > 0);
    if (pages.length > 0 && pages.length <= 40) return { kind: "pages", ...extra, paperId: ref.paper_id as string, pages };
  }
  if (ref.kind === "options" && str(ref.stem) !== undefined && Array.isArray(ref.options)) {
    const options = (ref.options as unknown[]).flatMap((o) => {
      const r = o as Record<string, unknown>;
      return str(r?.label) !== undefined && str(r?.text) !== undefined
        ? [{ label: r.label as string, text: r.text as string }]
        : [];
    });
    const highlight = str(ref.highlight);
    return { kind: "options", ...extra, stem: ref.stem as string, options, ...(highlight ? { highlight } : {}) };
  }
  return { kind: "other", value: ref };
}

/** A producer's flag on a draft, as plain text. */
export function flagText(flag: unknown): string {
  if (typeof flag === "string") return flag;
  const f = (flag ?? {}) as Record<string, unknown>;
  return str(f.message) ?? str(f.code) ?? JSON.stringify(flag);
}

// --- messages -------------------------------------------------------------------------------

/** For faculty, the server's own words are the useful ones: which validator failed, or which
 * version the item is at now. */
export function studioMessage(error: unknown): string {
  if (error instanceof ApiFailure && error.message && error.message !== error.code) {
    if (error.code === "invalid_review" || error.code === "review_conflict") return error.message;
  }
  if (error instanceof ApiFailure && error.status === 403) return "Only faculty can approve, edit or reject.";
  return message(error);
}

// --- keyboard (B41 decision 5) ------------------------------------------------------------

export const SHORTCUTS: readonly { keys: string; what: string; where: "queue" | "item" | "both" }[] = [
  { keys: "j / k", what: "Next / previous item", where: "queue" },
  { keys: "x", what: "Select the item for a bulk action", where: "queue" },
  { keys: "Enter", what: "Open the item", where: "queue" },
  { keys: "a", what: "Approve", where: "item" },
  { keys: "e", what: "Edit", where: "item" },
  { keys: "r", what: "Reject", where: "item" },
  { keys: "n", what: "Next pending item", where: "item" },
  { keys: "u", what: "Back to the queue", where: "item" },
  { keys: "Esc", what: "Cancel the edit or rejection", where: "item" },
  { keys: "?", what: "Show these shortcuts", where: "both" },
];

/** Shortcuts are off while someone types, and never steal the browser's own combinations. */
export function isShortcut(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "target">): boolean {
  if (event.ctrlKey || event.metaKey || event.altKey) return false;
  const target = event.target as HTMLElement | null;
  if (!target || typeof target.closest !== "function") return true;
  if (target.isContentEditable) return false;
  if (target.closest("input, textarea, select, [contenteditable='true']") !== null) return false;
  // Enter on a focused button or link is that control's own click, not "open the item".
  return !(event.key === "Enter" && target.closest("button, a") !== null);
}
