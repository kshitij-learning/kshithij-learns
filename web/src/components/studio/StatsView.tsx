"use client";

import { useQuery } from "@tanstack/react-query";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";

/** A rate as a percentage ("0.333" → "33%"), or a dash when nothing is decided yet. */
export function percent(rate: string | number | null | undefined): string {
  if (rate === null || rate === undefined) return "–";
  return `${Math.round(Number(rate) * 100)}%`;
}

/** Seconds as the largest whole unit: "45s", "12m", "3h", "2d". */
export function age(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "–";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

/** Review stats (§13): the queue now, and reviewer throughput over the last 30 days. */
export function StatsView() {
  const api = useApi();
  const stats = useQuery({
    queryKey: ["review-stats"],
    queryFn: async () => (await unwrap(api.GET("/v1/review/stats"))).data,
  });
  if (stats.isPending) return <Skeleton lines={6} />;
  if (stats.isError) return <ErrorNote error={stats.error} />;
  const { queue, reviewers, window_from, window_to } = stats.data;
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-extrabold tracking-tight">Review stats</h1>
      <div className="overflow-x-auto rounded-3xl border border-border bg-surface p-2 shadow-card">
        <table className="w-full border-collapse text-sm">
          <caption className="px-2 pt-2 pb-1 text-left font-extrabold">The queue now</caption>
          <thead>
            <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
              {["Kind", "Subject", "Layer", "Waiting", "Oldest", "Median wait", "Approved", "Edited", "Rejected"].map((h) => (
                <th key={h} scope="col" className="p-2">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {queue.length === 0 && (
              <tr>
                <td colSpan={9} className="p-2 text-muted-fg">
                  Nothing has been staged for review yet.
                </td>
              </tr>
            )}
            {queue.map((g) => (
              <tr key={`${g.kind}/${g.subject}/${g.layer}`} className="border-b border-border">
                <td className="p-2">{g.kind}</td>
                <td className="p-2">{g.subject}</td>
                <td className="p-2">{g.layer ?? "–"}</td>
                <td className="p-2">{g.pending}</td>
                <td className="p-2">{age(g.oldest_pending_seconds)}</td>
                <td className="p-2">{age(g.median_pending_seconds)}</td>
                <td className="p-2">
                  {g.approved} ({percent(g.approve_rate)})
                </td>
                <td className="p-2">
                  {g.edited} ({percent(g.edit_rate)})
                </td>
                <td className="p-2">
                  {g.rejected} ({percent(g.reject_rate)})
                  {Object.keys(g.rejected_by_code).length > 0 && (
                    <span className="block text-xs text-muted-fg">
                      {Object.entries(g.rejected_by_code)
                        .map(([code, n]) => `${code} ${n}`)
                        .join(", ")}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="overflow-x-auto rounded-3xl border border-border bg-surface p-2 shadow-card">
        <table className="w-full border-collapse text-sm">
          <caption className="px-2 pt-2 pb-1 text-left font-extrabold">
            Reviewers, {window_from} to {window_to}
          </caption>
          <thead>
            <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
              {["Reviewer", "Actions", "Approved", "Edited", "Rejected", "Active hours", "Per active hour"].map((h) => (
                <th key={h} scope="col" className="p-2">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {reviewers.length === 0 && (
              <tr>
                <td colSpan={7} className="p-2 text-muted-fg">
                  No reviews in this window.
                </td>
              </tr>
            )}
            {reviewers.map((r) => (
              <tr key={r.actor} className="border-b border-border">
                <td className="p-2">{r.actor}</td>
                <td className="p-2">{r.actions}</td>
                <td className="p-2">{r.approved}</td>
                <td className="p-2">{r.edited}</td>
                <td className="p-2">{r.rejected}</td>
                <td className="p-2">{r.active_hours}</td>
                <td className="p-2">{Number(r.actions_per_active_hour).toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
