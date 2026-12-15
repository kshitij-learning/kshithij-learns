"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useMemo, useState } from "react";

import { MathText } from "@/components/Math";
import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import {
  type BulkOut,
  type Filters,
  flagText,
  type Item,
  readFilters,
  STATES,
  studioMessage,
  writeFilters,
} from "@/lib/studio";

import { type BulkAct, useBulk, useCanAct, useItems, useShortcuts } from "./hooks";
import { RejectFields } from "./RejectFields";

/** A one-line summary of a draft for the list: its statement or text, if it has one. */
export function summary(item: Item): string {
  const d = item.draft as Record<string, unknown>;
  for (const key of ["statement", "text", "name", "title"]) {
    if (typeof d[key] === "string" && d[key]) return d[key] as string;
  }
  return item.entity_id;
}

function FilterBar({ filters, onChange }: { filters: Filters; onChange: (f: Filters) => void }) {
  const [draft, setDraft] = useState(filters);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onChange(draft);
  };
  const text = (key: "kind" | "subject" | "layer" | "concept", label: string) => (
    <label className="flex flex-col gap-1 text-xs font-bold text-muted-fg">
      {label}
      <input
        value={draft[key] ?? ""}
        onChange={(e) => setDraft({ ...draft, [key]: e.target.value || undefined })}
        className="h-9 w-36 rounded-xl border border-border-strong bg-surface px-3 text-sm font-normal text-fg focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring"
      />
    </label>
  );
  return (
    <form onSubmit={submit} aria-label="Filters" className="mb-5 flex flex-wrap items-end gap-3 rounded-3xl border border-border bg-surface p-4 shadow-card">
      <label className="flex flex-col gap-1 text-xs font-bold text-muted-fg">
        Status
        <select
          value={draft.state}
          onChange={(e) => {
            const next = { ...draft, state: e.target.value as Filters["state"] };
            setDraft(next);
            onChange(next);
          }}
          className="h-9 rounded-xl border border-border-strong bg-surface px-3 text-sm font-normal text-fg focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring"
        >
          {STATES.map((s) => (
            <option key={s} value={s}>
              {s === "all" ? "All" : s[0]?.toUpperCase() + s.slice(1)}
            </option>
          ))}
        </select>
      </label>
      {text("kind", "Kind")}
      {text("subject", "Subject")}
      {text("layer", "Layer")}
      {text("concept", "Concept")}
      <Button type="submit" variant="ghost">
        Filter
      </Button>
    </form>
  );
}

function BulkResult({ result }: { result: BulkOut }) {
  const refused = result.results.filter((r) => !r.ok);
  return (
    <div role="status" className="mb-4 rounded-2xl border border-border bg-success-soft p-3 text-sm text-success-soft-fg">
      <p>
        {result.done} decided{refused.length > 0 && `, ${refused.length} refused`}.
      </p>
      {refused.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-danger">
          {refused.map((r) => (
            <li key={r.item_id}>{r.detail ?? r.code}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function BulkBar({ selected, onDone }: { selected: Item[]; onDone: () => void }) {
  const bulk = useBulk();
  const [rejecting, setRejecting] = useState(false);
  const [result, setResult] = useState<BulkOut | null>(null);
  const run = (act: BulkAct) =>
    bulk.mutate(
      { items: selected, act },
      {
        onSuccess: (out) => {
          setResult(out);
          setRejecting(false);
          onDone();
        },
      },
    );
  return (
    <div className="mb-4 space-y-3">
      {result && <BulkResult result={result} />}
      {bulk.isError && (
        <p role="alert" className="text-sm text-danger">
          {studioMessage(bulk.error)}
        </p>
      )}
      {selected.length > 0 && (
        <div className="sticky top-16 z-20 flex flex-wrap items-center gap-3 rounded-3xl border border-border-strong bg-primary-soft p-3 text-primary-soft-fg shadow-pop">
          <span className="text-sm font-bold">{selected.length} selected</span>
          <Button disabled={bulk.isPending} onClick={() => run({ action: "approve" })}>
            Approve selected
          </Button>
          <Button variant="ghost" disabled={bulk.isPending} onClick={() => setRejecting((r) => !r)}>
            Reject selected…
          </Button>
          {rejecting && (
            <RejectFields
              busy={bulk.isPending}
              onCancel={() => setRejecting(false)}
              onReject={(reason, reason_code) => run({ action: "reject", reason, reason_code })}
            />
          )}
        </div>
      )}
    </div>
  );
}

/** The review queue (§13): filtered by status, kind, subject and layer (kept in the URL),
 * worked from the keyboard, with bulk approve and reject for faculty. */
export function QueueView() {
  const router = useRouter();
  const params = useSearchParams();
  const filters = useMemo(() => readFilters(new URLSearchParams(params.toString())), [params]);
  const items = useItems(filters);
  const canAct = useCanAct();
  const [cursor, setCursor] = useState(0);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  // An item decided on this device a moment ago leaves a filtered list at once, before the
  // refetch confirms it (hooks `useAct` updates the cached list).
  const list = useMemo(
    () => (items.data?.items ?? []).filter((i) => filters.state === "all" || i.state === filters.state),
    [items.data, filters.state],
  );
  const at = Math.min(cursor, Math.max(list.length - 1, 0));
  const selectable = (i: Item) => canAct && i.state === "pending";
  const selected = list.filter((i) => picked.has(i.item_id) && selectable(i));

  const toggle = (id: string) =>
    setPicked((p) => {
      const next = new Set(p);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const keys = useMemo(
    () => ({
      j: () => setCursor(Math.min(at + 1, list.length - 1)),
      k: () => setCursor(Math.max(at - 1, 0)),
      x: () => {
        const item = list[at];
        if (item && canAct && item.state === "pending") toggle(item.item_id);
      },
      Enter: () => {
        const item = list[at];
        if (item) router.push(`/studio/items/${item.item_id}`);
      },
    }),
    [at, list, canAct, router],
  );
  useShortcuts(keys);

  const change = (f: Filters) => {
    setCursor(0);
    setPicked(new Set());
    router.replace(`/studio${writeFilters(f)}`);
  };

  return (
    <section className="space-y-2">
      <h1 className="text-2xl font-extrabold tracking-tight">Review queue</h1>
      <FilterBar key={writeFilters(filters)} filters={filters} onChange={change} />
      {canAct && <BulkBar selected={selected} onDone={() => setPicked(new Set())} />}
      {items.isPending && <Skeleton lines={5} />}
      {items.isError && <ErrorNote error={items.error} />}
      {items.data && list.length === 0 && (
        <p className="rounded-3xl border border-dashed border-border-strong bg-surface p-6 text-center text-muted-fg">Nothing {filters.state === "all" ? "here" : filters.state} matches these filters.</p>
      )}
      {list.length > 0 && (
        <ul aria-label="Review items" className="divide-y divide-border overflow-hidden rounded-3xl border border-border bg-surface shadow-card">
          {list.map((item, i) => (
            <li
              key={item.item_id}
              data-testid="review-row"
              aria-current={i === at ? "true" : undefined}
              className={cn("flex items-start gap-3 p-4 transition hover:bg-bg", i === at && "bg-primary-soft/50 shadow-[inset_4px_0_0_var(--primary)]")}
            >
              {canAct && (
                <input
                  type="checkbox"
                  aria-label={`Select ${item.entity_id}`}
                  disabled={!selectable(item)}
                  checked={picked.has(item.item_id) && selectable(item)}
                  onChange={() => toggle(item.item_id)}
                  className="mt-1.5 size-4 accent-[var(--primary)]"
                />
              )}
              <div className="min-w-0 flex-1">
                <Link href={`/studio/items/${item.item_id}`} className="font-extrabold hover:text-primary hover:underline">
                  {item.entity_id}
                </Link>
                <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-xs font-semibold text-muted-fg">
                  {item.kind} · {item.subject}
                  {item.layer ? ` · ${item.layer}` : ""} · {item.state}
                </span>
                <p className="mt-1 truncate text-sm text-muted-fg">
                  <MathText text={summary(item)} />
                </p>
                {item.flags.length > 0 && (
                  <p className="mt-1.5 inline-block rounded-full bg-danger-soft px-2.5 py-0.5 text-xs font-bold text-danger-soft-fg">Flagged: {item.flags.map(flagText).join("; ")}</p>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {items.data?.next_cursor && <p className="text-xs text-muted-fg">Showing the oldest 200. Decide these to see more.</p>}
    </section>
  );
}
