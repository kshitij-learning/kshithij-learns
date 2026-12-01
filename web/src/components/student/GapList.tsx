import type { Evidence, Gap } from "@/lib/types";

const EVENTS: Record<string, string> = {
  misconception: "a wrong answer showing a misconception",
  concept_fallback: "a wrong answer",
  execution_slip: "a slip (does not count)",
  correct: "a right answer",
  probe_wrong: "a quick check answered wrong",
  probe_right: "a quick check answered right",
};

const pct = (p: number) => `${Math.round(p * 100)}%`;

export function describe(e: Evidence): string {
  const what = EVENTS[e.event] ?? e.event;
  return e.event === "execution_slip"
    ? `${what}: ${pct(e.gap_after)}`
    : `${what}: ${pct(e.gap_before)} → ${pct(e.gap_after)}${e.confirmed_after ? " (gap confirmed)" : ""}`;
}

/** How one concept's gap moved with the latest evidence. */
export function GapMove({ gap }: { gap: Gap }) {
  const last = gap.evidence[0];
  return (
    <p className="text-sm">
      <strong>{gap.concept_name}</strong>:{" "}
      {last ? `${pct(last.gap_before)} → ${pct(last.gap_after)}` : pct(gap.gap_probability)}
      {gap.confirmed ? ", gap confirmed" : ""}
    </p>
  );
}

/** The gap profile: each concept's likelihood of a gap, how much evidence is behind it, and
 * what moved it lately (B31). */
export function GapList({ gaps }: { gaps: Gap[] }) {
  if (!gaps.length) {
    return <p className="text-muted-fg">Answer a few questions and your gaps will show here.</p>;
  }
  return (
    <ul className="space-y-4">
      {gaps.map((g) => (
        <li key={g.concept_id} className="rounded-md border border-border p-3">
          <div className="flex items-baseline justify-between gap-2">
            <span className="font-medium">{g.concept_name}</span>
            <span className="text-sm">
              {pct(g.gap_probability)} likely gap{g.confirmed && <strong className="text-danger"> · confirmed</strong>}
            </span>
          </div>
          <div
            role="meter"
            aria-label={`${g.concept_name}: likelihood of a gap`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(g.gap_probability * 100)}
            className="mt-2 h-2 rounded bg-muted"
          >
            <div
              className={g.confirmed ? "h-2 rounded bg-danger" : "h-2 rounded bg-primary"}
              style={{ width: pct(g.gap_probability) }}
            />
          </div>
          <p className="mt-1 text-xs text-muted-fg">
            From {g.attempts} {g.attempts === 1 ? "answer" : "answers"}
          </p>
          {g.evidence.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-sm">
              {g.evidence.slice(0, 3).map((e, i) => (
                <li key={i}>{describe(e)}</li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}
