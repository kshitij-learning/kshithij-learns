"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Card } from "@/components/ui/card";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import { against, type Dimension, DIMENSIONS, usd } from "@/lib/ops";

import { Table } from "./Table";

const FIELD = "h-10 rounded-xl border border-border-strong bg-surface px-3 text-sm";

function Estimates() {
  const api = useApi();
  const q = useQuery({
    queryKey: ["ops-estimates"],
    queryFn: async () => (await unwrap(api.GET("/v1/cost/estimates"))).data.estimates,
  });
  if (q.isPending) return <Skeleton lines={5} />;
  if (q.isError) return <ErrorNote error={q.error} />;
  return (
    <Table
      title="Estimate against actual, all time"
      heads={["What", "Per", "Estimate", "Actual", "Actual ÷ estimate", "Measured on"]}
      empty="No estimates."
      rows={q.data.map((e) => ({
        key: e.estimate_id,
        cells: [
          e.description,
          e.unit,
          <span key="e" title={e.source}>{usd(e.estimate_usd)}</span>,
          usd(e.actual_usd),
          against(e.ratio),
          e.units_seen === 0 ? "no data yet" : `${e.units_seen}`,
        ],
      }))}
    />
  );
}

/** Spend for a window, broken down one way at a time, above the plan's estimates. */
export function CostView() {
  const api = useApi();
  const [by, setBy] = useState<Dimension>("task");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const range = { ...(from ? { from } : {}), ...(to ? { to } : {}) };
  const summary = useQuery({
    queryKey: ["ops-cost", from, to],
    queryFn: async () => (await unwrap(api.GET("/v1/cost/summary", { params: { query: range } }))).data.totals,
  });
  const groups = useQuery({
    queryKey: ["ops-cost", from, to, by],
    queryFn: async () =>
      (
        await unwrap(
          api.GET("/v1/cost/by/{dimension}", { params: { path: { dimension: by }, query: { ...range, limit: 100 } } }),
        )
      ).data,
  });
  const t = summary.data;
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-extrabold tracking-tight">Cost</h1>
      <Estimates />
      <Card className="space-y-4">
        <div className="flex flex-wrap items-end gap-3 text-sm font-semibold">
          <label className="grid gap-1">
            From
            <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className={FIELD} />
          </label>
          <label className="grid gap-1">
            To
            <input type="date" value={to} onChange={(e) => setTo(e.target.value)} className={FIELD} />
          </label>
          <label className="grid gap-1">
            Break down by
            <select value={by} onChange={(e) => setBy(e.target.value as Dimension)} className={FIELD}>
              {DIMENSIONS.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          {!from && !to && <p className="pb-2 font-normal text-muted-fg">The last 30 days (UTC)</p>}
        </div>
        {summary.isError && <ErrorNote error={summary.error} />}
        {t && (
          <p className="text-sm">
            <strong className="text-lg">{usd(t.cost_usd)}</strong> on {t.calls} calls. Of that, {usd(t.thinking_usd)} was
            thinking, {usd(t.failed_usd)} failed calls and {usd(t.retry_usd)} retries. Reused answers saved{" "}
            {usd(t.saved_usd)}.
          </p>
        )}
      </Card>
      {groups.isPending && <Skeleton lines={5} />}
      {groups.isError && <ErrorNote error={groups.error} />}
      {groups.data && (
        <Table
          title={`By ${DIMENSIONS.find((d) => d.id === by)?.label.toLowerCase()}`}
          heads={["Name", "Cost", "Calls", "Failed", "Tokens in", "Tokens out"]}
          empty="No model calls in this window."
          rows={groups.data.groups.map((g) => ({
            key: g.key ?? "none",
            cells: [
              <span key="n" className="break-all">{g.key ?? "not recorded"}</span>,
              usd(g.totals.cost_usd),
              g.totals.calls,
              usd(g.totals.failed_usd),
              g.totals.input_tokens.toLocaleString("en-IN"),
              (g.totals.output_tokens + g.totals.thinking_tokens).toLocaleString("en-IN"),
            ],
          }))}
        />
      )}
      {groups.data?.next_cursor && <p className="text-sm text-muted-fg">Showing the 100 largest.</p>}
    </section>
  );
}
