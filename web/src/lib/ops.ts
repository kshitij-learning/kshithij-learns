// The Ops Console's logic (B44), kept apart from the screens so it is tested on its own.
import type { components } from "@/lib/api-types";
import type { Tone } from "@/components/ui/pill";

type S = components["schemas"];
export type Run = S["RunLine"];
export type RunState = Run["state"];
export type Estimate = S["EstimateOut"];
export type OpsStatus = S["StatusOut"];

export const DIMENSIONS = [
  { id: "task", label: "Task" },
  { id: "model", label: "Model" },
  { id: "day", label: "Day" },
  { id: "service", label: "Service" },
  { id: "run", label: "Run" },
  { id: "entity_type", label: "Record type" },
  { id: "prompt_version", label: "Prompt version" },
  { id: "status", label: "Call outcome" },
] as const;
export type Dimension = (typeof DIMENSIONS)[number]["id"];

export const RUN_STATES: readonly RunState[] = [
  "running",
  "blocked",
  "paused",
  "budget_hold",
  "failed",
  "succeeded",
  "cancelled",
];

/** Dollars: cents for real sums, four significant places below one cent so nothing reads $0.00
 * that was not free. */
export function usd(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  const n = Number(value);
  if (n !== 0 && Math.abs(n) < 0.01) return `$${n.toPrecision(2)}`;
  return `$${n.toFixed(2)}`;
}

/** Actual over estimate, in words: "1.4× the estimate". */
export function against(ratio: string | number | null | undefined): string {
  if (ratio === null || ratio === undefined) return "–";
  return `${Number(ratio).toFixed(Number(ratio) < 0.1 ? 3 : 1)}×`;
}

/** Budget colour at the alert levels of §7.3: 50%, 80%, 100%. */
export function budgetTone(spent: string | number, cap: string | number): Tone {
  const share = Number(spent) / Number(cap);
  return share >= 0.8 ? "coral" : share >= 0.5 ? "amber" : "lime";
}

export function runTone(state: string): Tone {
  if (state === "succeeded") return "lime";
  if (state === "failed" || state === "blocked") return "coral";
  if (state === "paused" || state === "budget_hold") return "amber";
  return state === "running" ? "violet" : "plain";
}

/** What an operator may do to a run (the engine checks again). */
export function runActions(state: RunState): readonly ("pause" | "resume")[] {
  if (state === "running") return ["pause"];
  return ["blocked", "paused", "budget_hold", "failed"].includes(state) ? ["resume"] : [];
}

/** `<type>:<id>`, as the decision log names a record. */
export function isEntity(text: string): boolean {
  return /^[^:\s]+:\S/.test(text.trim());
}

export function when(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}
