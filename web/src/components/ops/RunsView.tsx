"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Pill } from "@/components/ui/pill";
import { useApi } from "@/lib/api";
import { ApiFailure, unwrap } from "@/lib/errors";
import { RUN_STATES, runActions, type RunState, runTone, usd, when } from "@/lib/ops";

import { Table } from "./Table";

const words = (state: string) => state.replaceAll("_", " ");

function RunDetail({ id }: { id: string }) {
  const api = useApi();
  const client = useQueryClient();
  const path = { params: { path: { run_id: id } } };
  const run = useQuery({
    queryKey: ["ops-run", id],
    queryFn: async () => (await unwrap(api.GET("/v1/runs/{run_id}", path))).data,
  });
  const act = useMutation({
    mutationFn: async (action: "pause" | "resume") =>
      action === "pause"
        ? (await unwrap(api.POST("/v1/runs/{run_id}/pause", path))).data
        : (await unwrap(api.POST("/v1/runs/{run_id}/resume", path))).data,
    onSettled: async () => {
      await client.invalidateQueries({ queryKey: ["ops-run", id] });
      await client.invalidateQueries({ queryKey: ["ops-runs"] });
    },
  });
  if (run.isPending) return <Skeleton lines={4} />;
  if (run.isError) return <ErrorNote error={run.error} />;
  const r = run.data;
  return (
    <Card className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-extrabold">
          {r.pipeline}: {r.chapter ?? r.subject}
        </h2>
        <Pill tone={runTone(r.state)}>{words(r.state)}</Pill>
        {runActions(r.state as RunState).map((a) => (
          <Button key={a} variant="soft" disabled={act.isPending} onClick={() => act.mutate(a)}>
            {a === "pause" ? "Pause" : "Resume"}
          </Button>
        ))}
      </div>
      {act.isError && (
        <p role="alert" className="font-semibold text-danger">
          {act.error instanceof ApiFailure ? act.error.message : "That did not work."}
        </p>
      )}
      {r.reason && <p>{r.reason}</p>}
      <p className="text-muted-fg">
        Steps:{" "}
        {Object.entries(r.steps)
          .map(([s, n]) => `${n} ${words(s)}`)
          .join(", ") || "none"}
        . Spend cap: {r.run_cap_usd ? usd(r.run_cap_usd) : "none"}.
      </p>
      {r.attention.length > 0 && (
        <Table
          title="Steps that need attention"
          heads={["Step", "Record", "State", "Attempts", "Last error"]}
          empty=""
          rows={r.attention.map((n) => ({
            key: n.step_id,
            cells: [n.step, n.entity_id, words(n.state), n.attempts, n.last_error ?? "–"],
          }))}
        />
      )}
    </Card>
  );
}

/** Pipeline runs, newest first; one opens above the list, where it can be paused or resumed. */
export function RunsView() {
  const api = useApi();
  const [state, setState] = useState<RunState | "">("");
  const [open, setOpen] = useState<string | null>(null);
  const runs = useInfiniteQuery({
    queryKey: ["ops-runs", state],
    initialPageParam: "",
    queryFn: async ({ pageParam }) =>
      (
        await unwrap(
          api.GET("/v1/runs", {
            params: { query: { ...(state ? { state } : {}), ...(pageParam ? { cursor: pageParam } : {}) } },
          }),
        )
      ).data,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-2xl font-extrabold tracking-tight">Runs</h1>
        <label className="flex items-center gap-2 text-sm font-semibold">
          State
          <select
            value={state}
            onChange={(e) => setState(e.target.value as RunState | "")}
            className="h-10 rounded-xl border border-border-strong bg-surface px-3"
          >
            <option value="">All</option>
            {RUN_STATES.map((s) => (
              <option key={s} value={s}>
                {words(s)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="text-sm text-muted-fg">
        Queued pipelines only. Steps started from the Studio&apos;s Papers and Chapters tabs run at once and appear under
        Cost, broken down by run.
      </p>
      {open && <RunDetail id={open} />}
      {runs.isPending && <Skeleton lines={5} />}
      {runs.isError && <ErrorNote error={runs.error} />}
      {runs.data && (
        <Table
          title="Pipeline runs"
          heads={["Started", "Pipeline", "Scope", "State", "Spent", "By", ""]}
          empty={state ? `No ${words(state)} runs.` : "No pipeline runs yet."}
          rows={runs.data.pages
            .flatMap((p) => p.runs)
            .map((r) => ({
              key: r.run_id,
              cells: [
                when(r.created_at),
                r.pipeline,
                r.chapter ?? r.subject,
                <Pill key="s" tone={runTone(r.state)}>{words(r.state)}</Pill>,
                usd(r.spent_usd),
                r.started_by,
                <Button key="o" variant="ghost" onClick={() => setOpen(r.run_id)} aria-label={`Open run ${r.run_id}`}>
                  Open
                </Button>,
              ],
            }))}
        />
      )}
      {runs.hasNextPage && (
        <Button variant="soft" disabled={runs.isFetchingNextPage} onClick={() => void runs.fetchNextPage()}>
          Show more
        </Button>
      )}
    </section>
  );
}
