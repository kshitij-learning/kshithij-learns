"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { MathText } from "@/components/Math";
import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { flagText, type ItemAction, type ItemDetail, nextPending, REJECT_CODES, studioMessage } from "@/lib/studio";

import { EditForm } from "./EditForm";
import { type Act, useAct, useCanAct, useItem, useItems, useShortcuts } from "./hooks";
import { RejectFields } from "./RejectFields";
import { SourcePanel } from "./SourcePanel";

function Value({ value }: { value: unknown }) {
  if (typeof value === "string") {
    return value === "" ? <span className="italic text-danger">(empty)</span> : <MathText text={value} />;
  }
  return <code className="text-xs">{JSON.stringify(value)}</code>;
}

export function DraftPanel({ title, payload }: { title: string; payload: Record<string, unknown> }) {
  return (
    <section aria-label={title} className="space-y-2 rounded-lg border border-border p-4">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-fg">{title}</h2>
      <dl className="space-y-2 text-sm">
        {Object.entries(payload).map(([key, value]) => (
          <div key={key}>
            <dt className="text-xs font-medium text-muted-fg">{key}</dt>
            <dd>
              <Value value={value} />
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const CODE_LABEL = Object.fromEntries(REJECT_CODES.map((c) => [c.code, c.label]));

function History({ actions }: { actions: ItemAction[] }) {
  if (actions.length === 0) return null;
  return (
    <section aria-label="History" className="text-sm">
      <h2 className="mb-1 font-semibold">History</h2>
      <ul className="space-y-1 text-muted-fg">
        {actions.map((a) => (
          <li key={a.action_id}>
            {a.action} by {a.actor} on version {a.version}, {new Date(a.created_at).toLocaleString()}
            {a.reason_code && ` (${CODE_LABEL[a.reason_code] ?? a.reason_code}: ${a.reason})`}
            {a.diff && ` · ${a.diff.length} change${a.diff.length === 1 ? "" : "s"}`}
          </li>
        ))}
      </ul>
    </section>
  );
}

const DONE: Record<string, string> = { approved: "Approved", edited: "Edited and approved", rejected: "Rejected" };

function Decide({ item, next }: { item: ItemDetail; next: string | null }) {
  const router = useRouter();
  const act = useAct(item);
  const [mode, setMode] = useState<"view" | "edit" | "reject">("view");
  const pending = item.state === "pending";
  const send = (a: Act) => {
    setMode("view");
    act.mutate(a);
  };
  const goNext = () => router.push(next ? `/studio/items/${next}` : "/studio");
  const keys = useMemo(() => {
    const map: Record<string, () => void> = {};
    if (mode !== "view") {
      map.Escape = () => setMode("view");
      return map;
    }
    if (pending && !act.isPending) {
      map.a = () => send({ action: "approve" });
      map.e = () => setMode("edit");
      map.r = () => setMode("reject");
    }
    map.n = goNext;
    map.u = () => router.push("/studio");
    return map;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, pending, act.isPending, next]);
  useShortcuts(keys);

  return (
    <div className="space-y-3">
      {act.isError && (
        <p role="alert" className="rounded-md border border-danger p-3 text-sm text-danger">
          Not saved: {studioMessage(act.error)}
        </p>
      )}
      {!pending && (
        <p role="status" className="rounded-md bg-muted p-3 text-sm">
          {DONE[item.state] ?? item.state}
          {act.isPending ? "… saving" : item.decided_by ? ` by ${item.decided_by}` : ""}.
        </p>
      )}
      {pending && mode === "view" && (
        <div className="flex flex-wrap gap-2">
          <Button disabled={act.isPending} onClick={() => send({ action: "approve" })}>
            Approve (a)
          </Button>
          <Button variant="ghost" disabled={act.isPending} onClick={() => setMode("edit")}>
            Edit (e)
          </Button>
          <Button variant="ghost" disabled={act.isPending} onClick={() => setMode("reject")}>
            Reject (r)
          </Button>
        </div>
      )}
      {pending && mode === "edit" && (
        <EditForm
          draft={item.draft}
          busy={act.isPending}
          onSave={(payload) => send({ action: "edit", payload })}
          onCancel={() => setMode("view")}
        />
      )}
      {pending && mode === "reject" && (
        <RejectFields
          busy={act.isPending}
          onReject={(reason, reason_code) => send({ action: "reject", reason, reason_code })}
          onCancel={() => setMode("view")}
        />
      )}
      <Button variant="ghost" onClick={goNext}>
        {next ? "Next pending item (n)" : "Back to the queue (n)"}
      </Button>
    </div>
  );
}

/** One review item (§13): the source beside the draft, the producer's flags, and approve,
 * edit or reject for faculty. */
export function RecordView({ id }: { id: string }) {
  const item = useItem(id);
  const queue = useItems({ state: "pending" });
  const canAct = useCanAct();
  if (item.isPending) return <Skeleton lines={8} />;
  if (item.isError) return <ErrorNote error={item.error} />;
  const data = item.data;
  const next = nextPending(queue.data?.items ?? [], data.item_id);
  return (
    <article className="space-y-4">
      <header className="space-y-1">
        <Link href="/studio" className="text-sm text-muted-fg underline">
          Review queue
        </Link>
        <h1 className="text-xl font-semibold">{data.entity_id}</h1>
        <p className="text-sm text-muted-fg">
          {data.kind} · {data.subject}
          {data.layer ? ` · ${data.layer}` : ""}
          {data.concept_id ? ` · ${data.concept_id}` : ""} · version {data.version} · {data.state} · from{" "}
          {data.submitted_by}
        </p>
      </header>
      {data.flags.length > 0 && (
        <ul aria-label="Flags" className="rounded-md border border-warning-border bg-warning-bg p-3 text-sm text-warning-fg">
          {data.flags.map((f, i) => (
            <li key={i}>{flagText(f)}</li>
          ))}
        </ul>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <SourcePanel sourceRef={data.source_ref} />
        <div className="space-y-4">
          <DraftPanel title="Draft" payload={data.draft} />
          {data.final && data.state === "edited" && <DraftPanel title="As approved" payload={data.final} />}
        </div>
      </div>
      {canAct ? (
        <Decide key={data.item_id} item={data} next={next} />
      ) : (
        <p className="text-sm text-muted-fg">Read only.</p>
      )}
      <History actions={data.actions} />
    </article>
  );
}
