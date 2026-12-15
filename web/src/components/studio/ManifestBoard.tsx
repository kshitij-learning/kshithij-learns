"use client";

import { useQuery } from "@tanstack/react-query";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { useApi } from "@/lib/api";
import { cn } from "@/lib/cn";
import { unwrap } from "@/lib/errors";
import type { ManifestNode } from "@/lib/studio";

const STATE_STYLE: Record<string, string> = {
  approved: "bg-success-soft text-success-soft-fg",
  staged: "bg-warning-bg text-warning-fg",
  rejected: "bg-danger-soft text-danger-soft-fg",
  pending: "bg-primary-soft text-primary-soft-fg",
};

/** The layers any node has a state for, in a stable order. */
export function layerColumns(nodes: readonly ManifestNode[]): string[] {
  return [...new Set(nodes.flatMap((n) => Object.keys(n.layers ?? {})))].sort();
}

/** Node × layer status (§13): read-only; locking a subject stays an admin API call. */
export function ManifestBoard() {
  const api = useApi();
  const manifest = useQuery({
    queryKey: ["manifest-board"],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/manifest", { params: { query: { layers: true, limit: 500 } } }))).data,
  });
  if (manifest.isPending) return <Skeleton lines={6} />;
  if (manifest.isError) return <ErrorNote error={manifest.error} />;
  const { nodes, locks } = manifest.data;
  const columns = layerColumns(nodes);
  return (
    <section className="space-y-3">
      <h1 className="text-2xl font-extrabold tracking-tight">Manifest</h1>
      {nodes.length === 0 ? (
        <p className="text-muted-fg">
          No concept nodes in the manifest yet. The concept graph (B10) fills it once faculty approve the nodes.
        </p>
      ) : (
        <>
          <ul className="flex flex-wrap gap-2 text-sm">
            {Object.entries(locks).map(([subject, lock]) => (
              <li key={subject} className="rounded-full bg-primary-soft px-3 py-1 font-semibold text-primary-soft-fg">
                {subject}: {lock ? `locked by ${lock.locked_by}, ${lock.nodes} nodes` : "not locked"}
              </li>
            ))}
          </ul>
          <div className="overflow-x-auto rounded-3xl border border-border bg-surface p-2 shadow-card">
            <table className="w-full border-collapse text-sm">
              <caption className="sr-only">Layer status per concept node</caption>
              <thead>
                <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
                  <th scope="col" className="p-2">
                    Concept
                  </th>
                  <th scope="col" className="p-2">
                    Chapter · group
                  </th>
                  {columns.map((c) => (
                    <th key={c} scope="col" className="p-2">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {nodes.map((n) => (
                  <tr key={n.concept_id} className="border-b border-border">
                    <th scope="row" className="p-2 text-left font-mono text-xs font-normal">
                      {n.concept_id}
                    </th>
                    <td className="p-2 text-muted-fg">
                      {n.chapter} · {n.topic_group}
                    </td>
                    {columns.map((c) => {
                      const state = n.layers?.[c];
                      return (
                        <td key={c} className="p-2">
                          {state ? (
                            <span className={cn("rounded-full px-2 py-0.5 text-xs font-bold", STATE_STYLE[state] ?? "bg-muted")}>{state}</span>
                          ) : (
                            <span className="text-xs text-muted-fg">–</span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {manifest.data.next_cursor && <p className="text-xs text-muted-fg">Showing the first 500 nodes.</p>}
        </>
      )}
    </section>
  );
}
