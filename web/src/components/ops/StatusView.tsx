"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { age } from "@/components/studio/StatsView";
import { Card } from "@/components/ui/card";
import { Pill } from "@/components/ui/pill";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import { budgetTone, runTone, usd } from "@/lib/ops";

function Tile({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card>
      <h2 className="mb-3 font-extrabold">{title}</h2>
      <div className="space-y-2 text-sm">{children}</div>
    </Card>
  );
}

/** Breakers, budget, runs and the review queue at a glance; refreshed every 30 seconds. */
export function StatusView() {
  const api = useApi();
  const status = useQuery({
    queryKey: ["ops-status"],
    refetchInterval: 30_000,
    queryFn: async () => (await unwrap(api.GET("/v1/ops/status"))).data,
  });
  if (status.isPending) return <Skeleton lines={6} />;
  if (status.isError) return <ErrorNote error={status.error} />;
  const s = status.data;
  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-extrabold tracking-tight">Status</h1>
        <Pill tone="plain">{s.environment}</Pill>
        <a
          href={s.dashboards_url}
          target="_blank"
          rel="noreferrer"
          className="ml-auto inline-flex items-center gap-1.5 text-sm font-semibold text-primary underline-offset-4 hover:underline"
        >
          Google Cloud dashboards
          <ExternalLink aria-hidden="true" className="size-4" />
        </a>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Tile title="Model budget today (UTC)">
          <p>
            <Pill tone={budgetTone(s.spent_today_usd, s.daily_cap_usd)}>
              {usd(s.spent_today_usd)} of {usd(s.daily_cap_usd)}
            </Pill>{" "}
            {s.service}
          </p>
          {s.today_by_service
            .filter((x) => x.service !== s.service)
            .map((x) => (
              <p key={x.service} className="text-muted-fg">
                {usd(x.spent_usd)} {x.service}, which has its own cap
              </p>
            ))}
        </Tile>
        <Tile title="Model connections">
          {s.breakers.length === 0 && (
            <p className="text-muted-fg">No model has been called since this server started.</p>
          )}
          {s.breakers.map((b) => (
            <p key={b.name}>
              <Pill tone={b.state === "closed" ? "lime" : b.state === "open" ? "coral" : "amber"}>
                {b.state === "closed" ? "working" : b.state === "open" ? "stopped" : "testing"}
              </Pill>{" "}
              {b.name}
            </p>
          ))}
          <p className="text-xs text-muted-fg">As seen by {s.service}. The tutor&apos;s service keeps its own.</p>
        </Tile>
        <Tile title="Review queue">
          <p>
            {s.review_pending} waiting
            {s.review_pending > 0 && `, the oldest for ${age(s.review_oldest_seconds)}`}
          </p>
        </Tile>
        <Tile title="Pipeline runs">
          {Object.keys(s.runs).length === 0 && <p className="text-muted-fg">No runs yet.</p>}
          <p className="flex flex-wrap gap-2">
            {Object.entries(s.runs).map(([state, n]) => (
              <Pill key={state} tone={runTone(state)}>
                {n} {state.replace("_", " ")}
              </Pill>
            ))}
          </p>
        </Tile>
      </div>
      <p className="text-sm text-muted-fg">
        Live for students: {s.content_versions.join(", ") || "nothing"}. Database schema {s.schema_version}.
      </p>
    </section>
  );
}
