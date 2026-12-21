"use client";

import { ArrowLeft, Copy, FileSearch, Network, RefreshCw } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { Pill } from "@/components/ui/pill";
import {
  CAP_USD,
  counts,
  failureText,
  ofPaper,
  PAPER_STATE,
  REVIEW_STATE,
  SUBJECTS,
  type Subject,
  sitting,
  spent,
  usd,
} from "@/lib/papers";

import {
  useCanRun,
  useDedupe,
  useDuplicates,
  useKey,
  useLocks,
  useMap,
  useMappings,
  usePaper,
  useRecheck,
  useTranscribe,
  useTranscription,
} from "./papers";

function Box({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-3 rounded-3xl border border-border bg-surface p-5 shadow-card">
      <h2 className="font-extrabold">{title}</h2>
      {children}
    </section>
  );
}

function Failure({ error }: { error: unknown }) {
  return (
    <p role="alert" className="rounded-2xl bg-danger-soft p-3 text-sm font-medium text-danger-soft-fg">
      {failureText(error)}
    </p>
  );
}

function Cap({ children }: { children: ReactNode }) {
  return <span className="text-xs text-muted-fg">{children}</span>;
}

function Layout({ id, canRun }: { id: string; canRun: boolean }) {
  const found = usePaper(id);
  const recheck = useRecheck(id);
  if (found.isPending) return <Skeleton lines={3} />;
  if (found.isError) return <ErrorNote error={found.error} />;
  const { paper } = found.data;
  const state = PAPER_STATE[paper.state];
  return (
    <Box title="Layout check">
      <p className="text-sm">
        <Pill tone={state.tone}>{state.label}</Pill> {paper.questions} questions · {counts(paper)} · {paper.pages} pages
      </p>
      {paper.issues.length > 0 && (
        <ul className="list-disc pl-5 text-sm text-danger-soft-fg">
          {paper.issues.map((i) => (
            <li key={`${i.code}-${i.message}`}>{i.message}</li>
          ))}
        </ul>
      )}
      {canRun && paper.state !== "valid" && (
        <Button variant="soft" onClick={() => recheck.mutate()} disabled={recheck.isPending}>
          <RefreshCw aria-hidden="true" className="size-4" />
          {recheck.isPending ? "Checking…" : "Check the layout again"}
        </Button>
      )}
      {recheck.isError && <Failure error={recheck.error} />}
    </Box>
  );
}

function Key({ id }: { id: string }) {
  const key = useKey(id);
  if (key.isPending) return <Skeleton lines={2} />;
  if (key.isError) return <ErrorNote error={key.error} />;
  return (
    <Box title="Answer key">
      {key.data === null ? (
        <p className="text-sm text-muted-fg">
          No key yet. Upload NTA&apos;s key PDF on the{" "}
          <Link href="/studio/papers" className="underline">
            Papers
          </Link>{" "}
          page.
        </p>
      ) : (
        <p className="text-sm">
          Version {key.data.version} from {key.data.source}: {key.data.matched.length} matched,{" "}
          {key.data.missing.length} missing, {key.data.dropped.length} dropped, {key.data.invalid.length} invalid.{" "}
          {key.data.matched.length - key.data.awaiting.length} questions carry their answer; {key.data.awaiting.length} wait for an approved transcription.
        </p>
      )}
    </Box>
  );
}

function Transcription({ id, canRun, valid }: { id: string; canRun: boolean; valid: boolean }) {
  const states = useTranscription(id);
  const run = useTranscribe(id);
  if (states.isPending) return <Skeleton lines={3} />;
  if (states.isError) return <ErrorNote error={states.error} />;
  const last = run.data?.at(-1);
  return (
    <Box title="Transcription">
      <p className="text-sm text-muted-fg">
        The model reads each subject&apos;s pages; faculty check the text beside the page in the review queue.
      </p>
      <ul className="divide-y divide-border text-sm">
        {states.data.subjects.map((s) => {
          const state = REVIEW_STATE[s.state];
          const canStart = canRun && valid && (s.state === "not_started" || s.state === "rejected");
          return (
            <li key={s.subject} className="flex flex-wrap items-center gap-3 py-2">
              <span className="w-28 font-bold">{s.subject}</span>
              <Pill tone={state.tone}>{state.label}</Pill>
              {s.flags > 0 && <Pill tone="amber">{s.flags} flagged</Pill>}
              {s.item_id && (
                <Link href={`/studio/items/${s.item_id}`} className="text-primary underline">
                  Open review
                </Link>
              )}
              {canStart && (
                <span className="ml-auto flex items-center gap-2">
                  <Cap>cap {usd(CAP_USD)} a request</Cap>
                  <Button
                    variant="soft"
                    onClick={() => run.mutate(s.subject as Subject)}
                    disabled={run.isPending}
                    aria-label={`Transcribe ${s.subject}`}
                  >
                    <FileSearch aria-hidden="true" className="size-4" />
                    {run.isPending && run.variables === s.subject ? "Transcribing…" : "Transcribe"}
                  </Button>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {run.isPending && <p className="text-sm text-muted-fg">This can take a few minutes for a long subject.</p>}
      {run.isError && <Failure error={run.error} />}
      {last && run.data && (
        <p role="status" className="text-sm">
          {last.subjects
            .map((s) =>
              s.status === "partial"
                ? `${s.subject} is still partial after ${run.data.length} requests; press Transcribe again to carry on`
                : `${s.subject}: ${s.status}, ${s.questions} questions, ${s.flagged} flagged (${s.reason})`,
            )
            .join(". ")}
          . Spent {usd(spent(run.data))}.
        </p>
      )}
    </Box>
  );
}

function Duplicates({ id, canRun }: { id: string; canRun: boolean }) {
  const pairs = useDuplicates();
  const run = useDedupe(id);
  const mine = (pairs.data?.pairs ?? []).filter((p) => ofPaper(id, p.question_id));
  return (
    <Box title="Duplicates">
      <p className="text-sm text-muted-fg">
        Approved questions are compared with every other paper&apos;s; a pair is flagged, never merged.
      </p>
      {canRun && (
        <div className="flex items-center gap-2">
          <Button variant="soft" onClick={() => run.mutate()} disabled={run.isPending}>
            <Copy aria-hidden="true" className="size-4" />
            {run.isPending ? "Looking…" : "Find duplicates"}
          </Button>
          <Cap>embeddings, under $0.01</Cap>
        </div>
      )}
      {run.isError && <Failure error={run.error} />}
      {run.data && (
        <p role="status" className="text-sm">
          Checked {run.data.questions} questions: {run.data.exact.length} exact and {run.data.near.length} near
          duplicates. Spent {usd(run.data.cost_usd)}.
        </p>
      )}
      {pairs.isError ? (
        <ErrorNote error={pairs.error} />
      ) : mine.length === 0 ? (
        <p className="text-sm text-muted-fg">No duplicates flagged for this paper.</p>
      ) : (
        <ul className="text-sm">
          {mine.map((p) => (
            <li key={`${p.question_id}-${p.duplicate_of}`}>
              {p.question_id} is a {p.kind} duplicate of {p.duplicate_of} ({Math.round(p.similarity * 100)}%,{" "}
              {p.status})
            </li>
          ))}
        </ul>
      )}
    </Box>
  );
}

function Mapping({ id, canRun, valid }: { id: string; canRun: boolean; valid: boolean }) {
  const locks = useLocks();
  const mapped = useMappings(id);
  const run = useMap(id);
  return (
    <Box title="Concept mapping">
      <p className="text-sm text-muted-fg">
        Each approved question is placed on a concept of its subject&apos;s locked graph; unsure ones go to faculty.
      </p>
      <ul className="divide-y divide-border text-sm">
        {SUBJECTS.map((subject) => {
          const locked = Boolean(locks.data?.[subject]);
          return (
            <li key={subject} className="flex flex-wrap items-center gap-3 py-2">
              <span className="w-28 font-bold">{subject}</span>
              {!locks.data ? null : locked ? (
                canRun &&
                valid && (
                  <span className="flex items-center gap-2">
                    <Button
                      variant="soft"
                      onClick={() => run.mutate(subject)}
                      disabled={run.isPending}
                      aria-label={`Map ${subject}`}
                    >
                      <Network aria-hidden="true" className="size-4" />
                      {run.isPending && run.variables === subject ? "Mapping…" : "Map to concepts"}
                    </Button>
                    <Cap>cap {usd(CAP_USD)}</Cap>
                  </span>
                )
              ) : (
                <span className="text-muted-fg">No concept graph yet</span>
              )}
            </li>
          );
        })}
      </ul>
      {run.isError && <Failure error={run.error} />}
      {run.data && (
        <p role="status" className="text-sm">
          {run.data.subject}: {run.data.mapped.length} mapped ({run.data.mapped.filter((m) => m.status === "review").length}{" "}
          sent to faculty), {run.data.skipped} already mapped. Spent {usd(run.data.cost_usd)}.
        </p>
      )}
      {mapped.isError ? (
        <ErrorNote error={mapped.error} />
      ) : (mapped.data?.questions.length ?? 0) > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">Each question&apos;s latest mapping</caption>
            <thead>
              <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
                {["Question", "Concept", "Status", "Signal"].map((h) => (
                  <th key={h} scope="col" className="p-2">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {mapped.data?.questions.map((q) => (
                <tr key={q.question_id} className="border-b border-border">
                  <td className="p-2 font-mono text-xs">{q.question_id}</td>
                  <td className="p-2">{q.concept_id ?? "–"}</td>
                  <td className="p-2">
                    <Pill tone={q.status === "applied" ? "lime" : "amber"}>
                      {q.status === "applied" ? "Applied" : "Faculty to decide"}
                    </Pill>
                  </td>
                  <td className="p-2 text-muted-fg">{q.signal}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-muted-fg">No question of this paper is mapped yet.</p>
      )}
    </Box>
  );
}

/** One paper (B46): its layout, key, transcription, duplicates and mapping, with the steps
 * ops and admin run from here. Each model step shows its spend cap beside its button. */
export function PaperView({ id }: { id: string }) {
  const canRun = useCanRun();
  const paper = usePaper(id);
  const valid = paper.data?.paper.state === "valid";
  return (
    <section className="space-y-4">
      <Link href="/studio/papers" className="inline-flex items-center gap-1 text-sm font-semibold text-muted-fg hover:text-fg">
        <ArrowLeft aria-hidden="true" className="size-4" />
        All papers
      </Link>
      <h1 className="text-2xl font-extrabold tracking-tight">
        {id}
        {paper.data && <span className="ml-2 text-base font-semibold text-muted-fg">{sitting(paper.data.paper.session)}</span>}
      </h1>
      <Layout id={id} canRun={canRun} />
      {paper.data && (
        <>
          <Key id={id} />
          <Transcription id={id} canRun={canRun} valid={valid} />
          <Duplicates id={id} canRun={canRun} />
          <Mapping id={id} canRun={canRun} valid={valid} />
        </>
      )}
    </section>
  );
}
