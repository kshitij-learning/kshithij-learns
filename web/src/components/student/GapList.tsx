import { cn } from "@/lib/cn";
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
    <p className="rounded-2xl bg-bg p-3 text-sm">
      <strong className="font-bold">{gap.concept_name}</strong>:{" "}
      {last ? `${pct(last.gap_before)} → ${pct(last.gap_after)}` : pct(gap.gap_probability)}
      {gap.confirmed ? ", gap confirmed" : ""}
    </p>
  );
}

/** The gap profile: each concept's likelihood of a gap, how much evidence is behind it, and
 * what moved it lately (B31). */
export function GapList({ gaps }: { gaps: Gap[] }) {
  if (!gaps.length) {
    return (
      <p className="rounded-3xl border border-dashed border-border-strong bg-surface p-6 text-center text-muted-fg">
        Answer a few questions and your gaps will show here.
      </p>
    );
  }
  return (
    <ul className="space-y-4">
      {gaps.map((g) => (
        <li key={g.concept_id} className="animate-rise rounded-3xl border border-border bg-surface p-5 shadow-card">
          <div className="flex items-start justify-between gap-3">
            <span className="font-bold leading-snug">{g.concept_name}</span>
            <span
              className={cn(
                "shrink-0 rounded-full px-3 py-1 text-xs font-extrabold",
                g.confirmed
                  ? "bg-danger-soft text-danger-soft-fg"
                  : g.gap_probability >= 0.5
                    ? "bg-primary-soft text-primary-soft-fg"
                    : "bg-success-soft text-success-soft-fg",
              )}
            >
              {pct(g.gap_probability)} likely gap{g.confirmed && <strong> · confirmed</strong>}
            </span>
          </div>
          <div
            role="meter"
            aria-label={`${g.concept_name}: likelihood of a gap`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(g.gap_probability * 100)}
            className="mt-3 h-3 overflow-hidden rounded-full bg-muted"
          >
            <div
              className={cn(
                "h-3 rounded-full transition-[width] duration-500",
                g.confirmed ? "bg-danger-bar" : g.gap_probability >= 0.5 ? "bg-primary" : "bg-success-bar",
              )}
              style={{ width: pct(g.gap_probability) }}
            />
          </div>
          <p className="mt-2 text-xs font-semibold text-muted-fg">
            From {g.attempts} {g.attempts === 1 ? "answer" : "answers"}
          </p>
          {g.evidence.length > 0 && (
            <ul className="mt-3 space-y-1 border-t border-border pt-3 text-sm text-muted-fg">
              {g.evidence.slice(0, 3).map((e, i) => (
                <li key={i} className="flex gap-2 before:mt-2 before:size-1.5 before:shrink-0 before:rounded-full before:bg-border-strong">
                  {describe(e)}
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}
