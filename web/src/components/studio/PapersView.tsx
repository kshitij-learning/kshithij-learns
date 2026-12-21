"use client";

import { FileKey2, FileUp } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useId, useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { Pill } from "@/components/ui/pill";
import { counts, failureText, type KeyImport, PAPER_STATE, type PaperLayout, sitting } from "@/lib/papers";

import { useCanRun, usePapers, useUploadKey, useUploadPaper } from "./papers";

function PdfForm({
  label,
  action,
  icon: Icon,
  busy,
  onFile,
}: {
  label: string;
  action: string;
  icon: typeof FileUp;
  busy: boolean;
  onFile: (file: File) => void;
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (file) onFile(file);
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
      <div className="min-w-64 flex-1">
        <label htmlFor={id} className="mb-1 block text-sm font-bold">
          {label}
        </label>
        <input
          id={id}
          type="file"
          accept="application/pdf,.pdf"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full rounded-xl border border-border-strong bg-surface p-2 text-sm file:mr-3 file:rounded-full file:border-0 file:bg-primary-soft file:px-3 file:py-1 file:font-bold file:text-primary-soft-fg"
        />
      </div>
      <Button type="submit" disabled={!file || busy}>
        <Icon aria-hidden="true" className="size-4" />
        {busy ? "Working…" : action}
      </Button>
    </form>
  );
}

function PaperResult({ found }: { found: PaperLayout }) {
  const { paper } = found;
  const state = PAPER_STATE[paper.state];
  return (
    <div role="status" className="rounded-2xl bg-primary-soft/50 p-3 text-sm">
      <p className="font-bold">
        <Link href={`/studio/papers/${paper.paper_id}`} className="underline">
          {paper.paper_id}
        </Link>{" "}
        ({sitting(paper.session)}) uploaded: <Pill tone={state.tone}>{state.label}</Pill>
      </p>
      <p className="text-muted-fg">
        {paper.questions} questions · {counts(paper)}
      </p>
      {paper.issues.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-danger-soft-fg">
          {paper.issues.map((i) => (
            <li key={`${i.code}-${i.message}`}>{i.message}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function KeyResult({ found }: { found: KeyImport }) {
  return (
    <div role="status" className="space-y-1 rounded-2xl bg-primary-soft/50 p-3 text-sm">
      <p className="font-bold">
        {found.source}: {found.lines} answers read
      </p>
      {found.papers.length === 0 ? (
        <p className="text-danger-soft-fg">
          None of these answers belong to a paper with a checked layout. Upload the question paper first.
        </p>
      ) : (
        <ul className="list-disc pl-5">
          {found.papers.map((p) => (
            <li key={p.paper_id}>
              <Link href={`/studio/papers/${p.paper_id}`} className="font-semibold underline">
                {p.paper_id}
              </Link>
              : {p.status === "stored" ? `stored as version ${p.report.version}` : "already stored"} ·{" "}
              {p.report.matched.length} matched, {p.report.missing.length} missing, {p.report.dropped.length} dropped
            </li>
          ))}
        </ul>
      )}
      <p className="text-muted-fg">{found.unmatched} answers are for papers not uploaded here (other shifts).</p>
      {found.unusual.length > 0 && (
        <p className="text-muted-fg">
          Worth a look: {found.unusual.map((u) => `${u.nta_question_id} “${u.printed}”`).join(", ")}
        </p>
      )}
    </div>
  );
}

function Uploads() {
  const paper = useUploadPaper();
  const key = useUploadKey();
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="space-y-3 rounded-3xl border border-border bg-surface p-5 shadow-card">
        <h2 className="font-extrabold">Upload a question paper</h2>
        <p className="text-sm text-muted-fg">
          NTA&apos;s JEE Main Paper 1 PDF, up to 25 MB. Its layout is read and checked at once; no model is called.
        </p>
        <PdfForm label="Question paper PDF" action="Upload paper" icon={FileUp} busy={paper.isPending} onFile={paper.mutate} />
        {paper.isError && (
          <p role="alert" className="rounded-2xl bg-danger-soft p-3 text-sm font-medium text-danger-soft-fg">
            {failureText(paper.error)}
          </p>
        )}
        {paper.data && <PaperResult found={paper.data} />}
      </section>
      <section className="space-y-3 rounded-3xl border border-border bg-surface p-5 shadow-card">
        <h2 className="font-extrabold">Upload an answer key</h2>
        <p className="text-sm text-muted-fg">
          NTA&apos;s published key PDF. Each uploaded paper it covers gets its answers; sending it again changes nothing.
        </p>
        <PdfForm label="Answer key PDF" action="Upload key" icon={FileKey2} busy={key.isPending} onFile={key.mutate} />
        {key.isError && (
          <p role="alert" className="rounded-2xl bg-danger-soft p-3 text-sm font-medium text-danger-soft-fg">
            {failureText(key.error)}
          </p>
        )}
        {key.data && <KeyResult found={key.data} />}
      </section>
    </div>
  );
}

/** The Papers tab (B46): every uploaded paper, and for ops and admin the two uploads. */
export function PapersView() {
  const canRun = useCanRun();
  const papers = usePapers();
  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-extrabold tracking-tight">Papers</h1>
      {canRun ? (
        <Uploads />
      ) : (
        <p className="text-sm text-muted-fg">Uploading papers and running their steps needs the ops or admin role.</p>
      )}
      {papers.isPending ? (
        <Skeleton lines={4} />
      ) : papers.isError ? (
        <ErrorNote error={papers.error} />
      ) : (
        <div className="overflow-x-auto rounded-3xl border border-border bg-surface p-2 shadow-card">
          <table className="w-full border-collapse text-sm">
            <caption className="px-2 pt-2 pb-1 text-left font-extrabold">Uploaded papers</caption>
            <thead>
              <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
                {["Paper", "Sitting", "Layout", "Questions", "Uploaded by"].map((h) => (
                  <th key={h} scope="col" className="p-2">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {papers.data.papers.length === 0 && (
                <tr>
                  <td colSpan={5} className="p-2 text-muted-fg">
                    No papers yet.
                  </td>
                </tr>
              )}
              {papers.data.papers.map((p) => {
                const state = PAPER_STATE[p.state];
                return (
                  <tr key={p.paper_id} data-testid="paper-row" className="border-b border-border">
                    <td className="p-2 font-bold">
                      <Link href={`/studio/papers/${p.paper_id}`} className="text-primary underline-offset-2 hover:underline">
                        {p.paper_id}
                      </Link>
                    </td>
                    <td className="p-2">{sitting(p.session)}</td>
                    <td className="p-2">
                      <Pill tone={state.tone}>{state.label}</Pill>
                    </td>
                    <td className="p-2">
                      {p.questions}
                      <span className="block text-xs text-muted-fg">{counts(p)}</span>
                    </td>
                    <td className="p-2 text-muted-fg">{p.uploaded_by}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
