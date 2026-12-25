import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// What the e2e tests know about the served content (B25 switch-over): the key sheet of the
// demo chapter's release, printed by `python -m kshitij.content.keysheet VERSION` on the
// kshitij-db-admin job and committed here. Which option is right and which shows a
// misconception comes from the sheet, so the tests never assume a letter. A release
// with other questions, options or matches needs a new sheet.
type Option = {
  label: string;
  is_correct: boolean;
  diagnosis?: { type: string; misconception_id?: string };
  card_id?: string; // for `explain diagnostic_cards:<id>` (v0.48)
};
type Entry = {
  question_id: string;
  concept_id: string;
  concept_name: string;
  chapter_id: string;
  chapter_name: string;
  type: "MCQ" | "numeric";
  correct_answer: string;
  options: Option[];
  card_id?: string; // a numeric question's fallback card
};
export const sheet = JSON.parse(
  readFileSync(fileURLToPath(new URL("./content/mat-conics-v4.json", import.meta.url)), "utf8"),
) as { version: string; questions: Entry[] };

export const RIGHT = new Map(sheet.questions.map((q) => [q.question_id, q.correct_answer]));
const optionWith = (type: (o: Option) => boolean) =>
  new Map(
    sheet.questions.flatMap((q) => {
      const label = q.options.find(type)?.label;
      return label ? [[q.question_id, label] as const] : [];
    }),
  );
export const MISCONCEPTION = optionWith((o) => o.diagnosis?.type === "misconception");
/** The report card a question's misconception option shows. */
export function cardFor(questionId: string): string {
  const options = sheet.questions.find((q) => q.question_id === questionId)?.options ?? [];
  return options.find((o) => o.label === MISCONCEPTION.get(questionId))?.card_id ?? "";
}
export const WRONG = optionWith((o) => !o.is_correct && o.diagnosis !== undefined);
export const HAS_NUMERIC = sheet.questions.some((q) => q.type === "numeric");

// The concept with the most questions that have a misconception option (ties by id): the
// demo seed confirms Asha's gap there (kshitij.demo.seed.script), and practising it soon
// serves a question with a misconception option.
const counts = new Map<string, Set<string>>();
for (const q of sheet.questions) {
  if (MISCONCEPTION.has(q.question_id)) {
    counts.set(q.concept_id, (counts.get(q.concept_id) ?? new Set()).add(q.question_id));
  }
}
const byCodePoint = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0); // as Python and SQL "C" sort
const focusId = [...counts.entries()].sort((a, b) => b[1].size - a[1].size || byCodePoint(a[0], b[0]))[0]?.[0];
const focus = sheet.questions.find((q) => q.concept_id === focusId);
if (!focus) throw new Error(`${sheet.version} has no misconception option`);
export const FOCUS = focus.concept_name;
export const CHAPTER = focus.chapter_name;
// Any release of the chapter: an admin may make another one live at any time (B48). A release
// that only rewords cards or reorders probes needs no new sheet.
export const CHAPTER_VERSION = new RegExp(`^${sheet.version.replace(/\d+$/, "\\d+")}$`);

// The Studio demo's drafts (kshitij.demo.review): the first eight misconception options by
// question id and label; the last one is staged without its why_held.
const drafts = sheet.questions
  .flatMap((q) =>
    q.options.filter((o) => o.diagnosis?.type === "misconception").map((o) => [q.question_id, o.label] as const),
  )
  .sort((a, b) => byCodePoint(a[0], b[0]) || byCodePoint(a[1], b[1]))
  .slice(0, 8);
const flagged = drafts[drafts.length - 1];
export const FLAGGED_DRAFT = flagged ? `${flagged[0]}:${flagged[1]}` : "";

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export const startsWith = (text: string) => new RegExp(`^${escape(text)}`);
export const named = (text: string) => new RegExp(escape(text));
