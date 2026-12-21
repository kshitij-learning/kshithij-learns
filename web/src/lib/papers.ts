// The Studio's Papers tab (B46): types and the pure helpers its screens share.
import type { components } from "@/lib/api-types";
import { ApiFailure, message } from "@/lib/errors";

type S = components["schemas"];
export type Paper = S["PaperOut"];
export type PaperLayout = S["PaperLayoutOut"];
export type KeyReport = S["KeyReportOut"];
export type KeyImport = S["KeyImportOut"];
export type TranscribeResult = S["TranscribeOut"];
export type SubjectState = S["SubjectStateOut"];
export type Mapping = S["PaperMappingOut"];
export type DuplicatePair = S["FlaggedOut"];

export const SUBJECTS = ["Physics", "Chemistry", "Mathematics"] as const;
export type Subject = (typeof SUBJECTS)[number];

/** The most a single model request from this tab may spend (the API's per-request cap). */
export const CAP_USD = 1;
/** The API's own default, calibrated live at B14 (evidence/M4/LIVE.md). */
export const DEDUPE_THRESHOLD = 0.92;
/** `kshitij-smoke transcribe` asks again while a subject is partial, at most this often. */
export const TRANSCRIBE_ROUNDS = 8;

export const PAPER_STATE = {
  uploaded: { label: "Uploaded", tone: "plain" },
  parsed: { label: "Read, not checked", tone: "amber" },
  valid: { label: "Layout OK", tone: "lime" },
  invalid: { label: "Layout problems", tone: "coral" },
} as const;

export const REVIEW_STATE = {
  not_started: { label: "Not started", tone: "plain" },
  pending: { label: "Waiting for review", tone: "amber" },
  approved: { label: "Approved", tone: "lime" },
  edited: { label: "Approved with edits", tone: "lime" },
  rejected: { label: "Rejected", tone: "coral" },
} as const;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The paper's sitting as NTA prints it ("2026-04-04 Shift 2") → "4 Apr 2026, Shift 2". */
export function sitting(session: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2}) (Shift \d+)$/.exec(session);
  if (!m) return session;
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}, ${m[4]}`;
}

/** Counts per subject as "Physics 20 + 5". */
export function counts(paper: Pick<Paper, "by_subject">): string {
  return paper.by_subject.map((s) => `${s.subject} ${s.mcq} + ${s.numeric}`).join(" · ");
}

/** A dollar amount as the API sends it ("0.0123") → "$0.012". */
export function usd(value: string | number): string {
  const n = Number(value);
  return `$${n < 0.01 && n > 0 ? n.toFixed(4) : n.toFixed(2)}`;
}

/** What to tell ops when the API refuses: its own detail (it names the paper, the shift or
 * the size), or the plain message for codes the student app already words. */
export function failureText(error: unknown): string {
  if (error instanceof ApiFailure && error.message && error.message !== error.code) return error.message;
  return message(error);
}

/** A question belongs to the paper whose id prefixes its own ("JEE_APR26_4S2_Q003"). */
export function ofPaper(paperId: string, questionId: string): boolean {
  return questionId.startsWith(`${paperId}_`);
}

/** Runs one transcription request, then again while any subject comes back `partial` (each
 * request stops after 150 s and the next carries on from the result cache), at most
 * TRANSCRIBE_ROUNDS requests. Returns every round, last one last. */
export async function transcribeUntilDone(
  once: () => Promise<TranscribeResult>,
  rounds = TRANSCRIBE_ROUNDS,
): Promise<TranscribeResult[]> {
  const out: TranscribeResult[] = [];
  for (let i = 0; i < rounds; i++) {
    const result = await once();
    out.push(result);
    if (!result.subjects.some((s) => s.status === "partial")) break;
  }
  return out;
}

/** The total cost of several rounds. */
export function spent(results: readonly { cost_usd: string }[]): number {
  return results.reduce((sum, r) => sum + Number(r.cost_usd), 0);
}
