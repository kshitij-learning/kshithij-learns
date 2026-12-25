"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Pill } from "@/components/ui/pill";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import { isEntity, usd, when } from "@/lib/ops";

import { Table } from "./Table";

function Entity({ value, open }: { value: string; open: (entity: string) => void }) {
  return (
    <button type="button" onClick={() => open(value)} className="break-all text-left font-semibold text-primary hover:underline">
      {value}
    </button>
  );
}

function Chain({ entity, open }: { entity: string; open: (entity: string) => void }) {
  const api = useApi();
  const q = useQuery({
    queryKey: ["ops-explain", entity],
    queryFn: async () => (await unwrap(api.GET("/v1/decisions/explain", { params: { query: { entity } } }))).data,
  });
  if (q.isPending) return <Skeleton lines={4} />;
  if (q.isError) return <ErrorNote error={q.error} />;
  const { decisions, cost_usd, truncated, entities } = q.data;
  return (
    <Card className="space-y-4">
      <h2 className="font-extrabold break-all">Why {entity}</h2>
      <p className="text-sm text-muted-fg">
        Decisions: {decisions.length}, over records: {entities.length}. Model calls: {usd(cost_usd)}.
        {truncated && " The chain is longer than shown."}
      </p>
      {decisions.length === 0 && <p className="text-sm">Nothing is recorded for this.</p>}
      <ol className="space-y-3 text-sm">
        {decisions.map(({ depth, decision: d }) => (
          <li key={d.decision_id} style={{ marginLeft: `${Math.min(depth, 6) * 1.25}rem` }} className="border-l-2 border-border pl-3">
            <Pill tone="violet">{d.kind.replaceAll("_", " ")}</Pill> <strong>{d.outcome}</strong> by {d.actor},{" "}
            {when(d.created_at)}
            <br />
            <Entity value={`${d.entity_type}:${d.entity_id}`} open={open} />
            {d.reason && <p className="text-muted-fg">{d.reason}</p>}
          </li>
        ))}
      </ol>
    </Card>
  );
}

/** The decision log, newest first, and the chain behind any record. */
export function DecisionsView() {
  const api = useApi();
  const [text, setText] = useState("");
  const [entity, setEntity] = useState("");
  const [bad, setBad] = useState(false);
  const log = useInfiniteQuery({
    queryKey: ["ops-decisions"],
    initialPageParam: "",
    queryFn: async ({ pageParam }) =>
      (
        await unwrap(
          api.GET("/v1/decisions", { params: { query: { limit: 50, ...(pageParam ? { cursor: pageParam } : {}) } } }),
        )
      ).data,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const open = (value: string) => {
    setText(value);
    setEntity(value);
    setBad(false);
  };
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-extrabold tracking-tight">Decisions</h1>
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (isEntity(text)) open(text.trim());
          else setBad(true);
        }}
      >
        <label className="grid min-w-72 flex-1 gap-1 text-sm font-semibold">
          Explain a record
          <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="type:id" aria-invalid={bad} />
        </label>
        <Button type="submit">Explain</Button>
      </form>
      {bad && <p role="alert" className="text-sm font-semibold text-danger">Write it as type:id, or pick one below.</p>}
      {entity && <Chain entity={entity} open={open} />}
      {log.isPending && <Skeleton lines={6} />}
      {log.isError && <ErrorNote error={log.error} />}
      {log.data && (
        <Table
          title="Latest decisions, last 30 days"
          heads={["When", "Kind", "Record", "Outcome", "By", "Reason"]}
          empty="No decisions in the last 30 days."
          rows={log.data.pages
            .flatMap((p) => p.decisions)
            .map((d) => ({
              key: d.decision_id,
              cells: [
                when(d.created_at),
                d.kind.replaceAll("_", " "),
                <Entity key="e" value={`${d.entity_type}:${d.entity_id}`} open={open} />,
                <span key="o" className="break-all">{d.outcome}</span>,
                <span key="a" className="break-all">{d.actor}</span>,
                d.reason ?? "–",
              ],
            }))}
        />
      )}
      {log.hasNextPage && (
        <Button variant="soft" disabled={log.isFetchingNextPage} onClick={() => void log.fetchNextPage()}>
          Show more
        </Button>
      )}
    </section>
  );
}
