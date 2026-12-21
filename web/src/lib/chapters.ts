// The Studio's Chapters tab (B47): types, the build's steps and the pure helpers.
import type { components } from "@/lib/api-types";

type S = components["schemas"];
export type Chapter = S["ChapterOut"];
export type ChapterBuild = S["ChapterBuildOut"];
export type Release = S["ReleaseOut"];
export type Cell = S["CellOut"];
export type LayerRun = S["LayerRunOut"];
export type MatchRun = S["MatchOut"];
export type LayerId = "L1" | "L2" | "L3" | "L4" | "L9" | "L5" | "L6" | "L8" | "L1B";

type Layer = { id: LayerId; name: string; kind: string };
/** Before the vocabulary: what each concept says and how it is tested. */
export const CONTENT: readonly Layer[] = [
  { id: "L1", name: "Factsheets", kind: "layer_l1" },
  { id: "L2", name: "Exam pattern", kind: "layer_l2" },
  { id: "L3", name: "Objectives", kind: "layer_l3" },
  { id: "L4", name: "Prerequisites", kind: "layer_l4" },
  { id: "L9", name: "Question templates", kind: "layer_l9" },
];
export const MISCONCEPTIONS: readonly Layer[] = [{ id: "L5", name: "Misconceptions", kind: "layer_l5" }];
export const CARD_PARTS: readonly Layer[] = [
  { id: "L6", name: "Wrong-answer templates", kind: "layer_l6" },
  { id: "L8", name: "Probes", kind: "layer_l8" },
  { id: "L1B", name: "Factsheet back-links", kind: "layer_l1b" },
];
export const LAYERS = [...CONTENT, ...MISCONCEPTIONS, ...CARD_PARTS];

export const CELL_STATE = {
  blocked: { label: "Not yet", tone: "plain" },
  ready: { label: "Ready to run", tone: "violet" },
  pending: { label: "Waiting for review", tone: "amber" },
  approved: { label: "Approved", tone: "lime" },
} as const;

export type Tally = Record<Cell["state"], number>;
export function tally(cells: readonly Pick<Cell, "state">[]): Tally {
  const out: Tally = { blocked: 0, ready: 0, pending: 0, approved: 0 };
  for (const c of cells) out[c.state] += 1;
  return out;
}

/** One request's scope. `fresh` when faculty rejected the last draft: a plain run would get
 * the same cached answer back (v0.43). */
export type Target = { scope: string; fresh: boolean };

/** The concepts a layer can run for now. */
export function layerTargets(build: ChapterBuild, layer: LayerId): Target[] {
  return build.concepts.flatMap((c) => {
    const cell = c.layers[layer];
    return cell?.state === "ready" ? [{ scope: c.concept_id, fresh: cell.rejected }] : [];
  });
}

/** The concepts with a question whose options can be matched now. */
export function matchTargets(build: ChapterBuild): Target[] {
  const out = new Map<string, boolean>();
  for (const q of build.questions)
    if (q.state === "ready") out.set(q.concept_id, (out.get(q.concept_id) ?? false) || q.rejected);
  return [...out].map(([scope, fresh]) => ({ scope, fresh }));
}

/** Every concept has every layer approved: a release then has all its parts. */
export function layersDone(build: ChapterBuild): boolean {
  return LAYERS.every((l) => build.concepts.every((c) => c.layers[l.id]?.state === "approved"));
}

export function totalSpent(build: ChapterBuild): number {
  return Object.values(build.spent).reduce((sum, v) => sum + Number(v), 0);
}

/** One request per concept, one after another: a whole chapter in one request passes the
 * 300 s limit (v0.41). Stops between requests once `stopped`, and at the first failure. */
export async function runEach(
  targets: readonly Target[],
  once: (t: Target) => Promise<string[]>,
  progress: (done: number, statuses: string[]) => void,
  stopped: () => boolean,
): Promise<void> {
  const statuses: string[] = [];
  for (const [i, t] of targets.entries()) {
    if (stopped()) return;
    statuses.push(...(await once(t)));
    progress(i + 1, [...statuses]);
  }
}

/** What a run did, from each concept's (or question's) status. */
export function outcome(statuses: readonly string[]): string {
  const n = (s: string) => statuses.filter((x) => x === s).length;
  const parts = [`${n("staged")} sent to review`];
  if (n("human")) parts.push(`${n("human")} sent to review with failed checks`);
  if (n("skipped")) parts.push(`${n("skipped")} already done or waiting`);
  if (n("blocked")) parts.push(`${n("blocked")} not ready`);
  return parts.join(", ");
}
