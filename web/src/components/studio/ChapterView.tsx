"use client";

import { ArrowLeft, BookOpen, Package, Play, Puzzle, Split } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { Pill } from "@/components/ui/pill";
import {
  CARD_PARTS,
  CELL_STATE,
  type ChapterBuild,
  CONTENT,
  LAYERS,
  layersDone,
  layerTargets,
  matchTargets,
  MISCONCEPTIONS,
  outcome,
  type Release,
  type Tally,
  tally,
  totalSpent,
} from "@/lib/chapters";
import { CAP_USD, failureText, usd } from "@/lib/papers";

import { type Run, useChapter, useGoLive, useRunner } from "./chapters";
import { ReleaseState } from "./ChaptersView";
import { useCanRun, useIsAdmin } from "./papers";

type Runner = ReturnType<typeof useRunner>;
type StepProps = { build: ChapterBuild; runner: Runner; canRun: boolean };

function Box({ title, about, children }: { title: string; about: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-3 rounded-3xl border border-border bg-surface p-5 shadow-card">
      <h2 className="font-extrabold">{title}</h2>
      <p className="text-sm text-muted-fg">{about}</p>
      {children}
    </section>
  );
}

function Counts({ of }: { of: Tally }) {
  return (
    <span className="flex flex-wrap gap-1">
      {(["approved", "pending", "ready", "blocked"] as const)
        .filter((s) => of[s] > 0)
        .map((s) => (
          <Pill key={s} tone={CELL_STATE[s].tone}>
            {of[s]} {CELL_STATE[s].label.toLowerCase()}
          </Pill>
        ))}
    </span>
  );
}

/** The step's run in progress, what it did, or why it stopped. */
function Progress({ run, step }: { run: Run | null; step: string }) {
  if (run?.step !== step) return null;
  if (run.running)
    return (
      <p role="status" className="w-full text-sm text-muted-fg">
        Working: {run.done} of {run.total} done. Keep this page open; a request can take a few minutes.
      </p>
    );
  if (run.error)
    return (
      <p role="alert" className="w-full rounded-2xl bg-danger-soft p-3 text-sm font-medium text-danger-soft-fg">
        Stopped after {run.done} of {run.total}: {failureText(run.error)}
        <span className="block font-normal">Run it again to carry on; finished concepts are skipped.</span>
      </p>
    );
  return (
    <p role="status" className="w-full text-sm">
      Done: {outcome(run.statuses)}.
    </p>
  );
}

function RunButton({
  label,
  icon: Icon = Play,
  runner,
  cap,
  onRun,
}: {
  label: string;
  icon?: typeof Play;
  runner: Runner;
  cap?: string;
  onRun: () => void;
}) {
  return (
    <span className="ml-auto flex items-center gap-2">
      {cap && <span className="text-xs text-muted-fg">{cap}</span>}
      <Button variant="soft" onClick={onRun} disabled={runner.run?.running}>
        <Icon aria-hidden="true" className="size-4" />
        {label}
      </Button>
    </span>
  );
}

function ReviewLink({ kind, subject }: { kind: string; subject: string }) {
  return (
    <Link href={`/studio?kind=${kind}&subject=${subject}`} className="text-primary underline">
      Review
    </Link>
  );
}

function Spent({ build, step }: { build: ChapterBuild; step: string }) {
  const cost = build.spent[step];
  return cost ? <span className="text-xs text-muted-fg">spent {usd(cost)}</span> : null;
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
const CAP = `cap ${usd(CAP_USD)} a concept`;

function Layers({ of, build, runner, canRun }: StepProps & { of: typeof LAYERS }) {
  return (
    <ul className="divide-y divide-border text-sm">
      {of.map((layer) => {
        const counted = tally(build.concepts.flatMap((c) => c.layers[layer.id] ?? []));
        const targets = layerTargets(build, layer.id);
        return (
          <li key={layer.id} aria-label={layer.name} className="flex flex-wrap items-center gap-3 py-2">
            <span className="w-44 font-bold">{layer.name}</span>
            <Counts of={counted} />
            <Spent build={build} step={layer.id} />
            {counted.pending > 0 && <ReviewLink kind={layer.kind} subject={build.subject} />}
            {canRun && targets.length > 0 && (
              <RunButton
                label={`Write for ${plural(targets.length, "concept")}`}
                cap={CAP}
                runner={runner}
                onRun={() => runner.layer(layer.id, targets)}
              />
            )}
            <Progress run={runner.run} step={layer.id} />
          </li>
        );
      })}
    </ul>
  );
}

function Vocabulary({ build, runner, canRun }: StepProps) {
  const words = build.vocabulary;
  const state = CELL_STATE[words.state];
  return (
    <Box
      title="2. Vocabulary"
      about={`The words that link a question to a misconception, shared by all of ${build.subject}. New words from this chapter are approved here before the question templates that use them.`}
    >
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Pill tone={state.tone}>{state.label}</Pill>
        <Spent build={build} step="vocabulary" />
        {words.item_id && (
          <Link href={`/studio/items/${words.item_id}`} className="text-primary underline">
            Open review
          </Link>
        )}
        {words.state === "blocked" && (
          <span className="text-muted-fg">Every concept needs its question templates written first.</span>
        )}
        {words.state === "approved" && <span className="text-muted-fg">No new words to add.</span>}
        {canRun && words.state === "ready" && (
          <RunButton
            label="Propose the new words"
            icon={BookOpen}
            cap={`cap ${usd(CAP_USD)}`}
            runner={runner}
            onRun={runner.vocabulary}
          />
        )}
        <Progress run={runner.run} step="vocabulary" />
      </div>
      {words.new_tokens.length > 0 && (
        <p className="text-sm">
          New: <span className="font-mono text-xs">{words.new_tokens.join(", ")}</span>
        </p>
      )}
      {words.merged.length > 0 && (
        <p className="text-sm">
          Edit the waiting question templates before approving them:{" "}
          {words.merged.map((m) => `use ${m.use} for ${m.token}`).join("; ")}.
        </p>
      )}
    </Box>
  );
}

function Matching({ build, runner, canRun }: StepProps) {
  const counted = tally(build.questions);
  const targets = matchTargets(build);
  return (
    <Box
      title="5. Match wrong options"
      about="Each wrong option of a past question is matched to a misconception, a careless slip, or neither."
    >
      {build.questions.length === 0 ? (
        <p className="text-sm text-muted-fg">No multiple-choice question with an answer is mapped to this chapter.</p>
      ) : (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="font-bold">{plural(build.questions.length, "question")}</span>
          <Counts of={counted} />
          <Spent build={build} step="match" />
          {counted.pending > 0 && <ReviewLink kind="option_match" subject={build.subject} />}
          {canRun && targets.length > 0 && (
            <RunButton
              label={`Match ${plural(counted.ready, "question")}`}
              icon={Split}
              cap={CAP}
              runner={runner}
              onRun={() => runner.match(targets)}
            />
          )}
          <Progress run={runner.run} step="match" />
        </div>
      )}
    </Box>
  );
}

/** What the change does to students, before it is made. */
function Confirm({
  release,
  current,
  busy,
  onYes,
  onCancel,
}: {
  release: Release;
  current: string | null;
  busy: boolean;
  onYes: () => void;
  onCancel: () => void;
}) {
  return (
    <div role="group" aria-label="Confirm" className="flex w-full flex-wrap items-center gap-2 rounded-2xl bg-warning-bg p-3 text-warning-fg">
      <p className="grow">
        {release.served
          ? "Students will no longer see this chapter."
          : current
            ? `Students will get ${release.version_id} instead of ${current}.`
            : `Students will see this chapter for the first time, with ${release.version_id}.`}
      </p>
      <Button onClick={onYes} disabled={busy}>
        {release.served ? "Yes, take it offline" : "Yes, go live"}
      </Button>
      <Button variant="ghost" onClick={onCancel} disabled={busy}>
        Cancel
      </Button>
    </div>
  );
}

function Compile({ build, runner, canRun }: StepProps) {
  const isAdmin = useIsAdmin();
  const live = useGoLive(build.chapter_id);
  const [asked, setAsked] = useState<Release | null>(null);
  const ready = layersDone(build);
  const unmatched = build.questions.filter((q) => q.state !== "approved");
  return (
    <Box
      title="6. Release"
      about="Cards are put together from approved content, with no model call. Faculty approval publishes them; an admin then makes a release live for students."
    >
      {ready && unmatched.length > 0 && (
        <p className="text-sm">
          Left out until their options are matched and approved: {unmatched.map((q) => q.question_id).join(", ")}.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {!ready && <span className="text-muted-fg">Opens once every concept&apos;s content is approved.</span>}
        {canRun && ready && (
          <RunButton
            label={`Compile ${build.next_version}`}
            icon={Package}
            runner={runner}
            onRun={() => runner.compile(build.next_version)}
          />
        )}
        <Progress run={runner.run} step="compile" />
      </div>
      {build.releases.length > 0 && (
        <ul className="divide-y divide-border text-sm">
          {build.releases.map((r) => (
            <li key={r.version_id} className="flex flex-wrap items-center gap-3 py-2">
              <span className="font-bold">{r.version_id}</span>
              <ReleaseState release={r} />
              <span className="text-muted-fg">
                {plural(r.questions, "question")}, {plural(r.cards, "card")}
                {r.left_out.length > 0 && `; left out: ${r.left_out.join(", ")}`}
              </span>
              {r.item_id && (
                <Link href={`/studio/items/${r.item_id}`} className="text-primary underline">
                  Open review
                </Link>
              )}
              {isAdmin && r.state === "published" && !asked && (
                <Button
                  variant={r.served ? "ghost" : "soft"}
                  className="ml-auto"
                  onClick={() => {
                    live.reset();
                    setAsked(r);
                  }}
                >
                  {r.served ? "Take offline" : "Go live"}
                </Button>
              )}
              {asked?.version_id === r.version_id && (
                <Confirm
                  release={r}
                  current={build.live_version}
                  busy={live.isPending}
                  onCancel={() => setAsked(null)}
                  onYes={() => live.mutate(r.served ? null : r.version_id, { onSettled: () => setAsked(null) })}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {live.isError && <ErrorNote error={live.error} />}
      {live.data && (
        <p role="status" className="text-sm">
          {live.data.version_id
            ? `${live.data.version_id} is live. Students get it within a few seconds.`
            : "The chapter is offline. Students stop seeing it within a few seconds."}
        </p>
      )}
      {build.live_history.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer font-semibold">What was live, and when</summary>
          <ul className="mt-2 space-y-1 text-muted-fg">
            {build.live_history.map((h) => (
              <li key={h.changed_at}>
                {new Date(h.changed_at).toLocaleString()}: {h.version_id ? `${h.version_id} live` : "taken offline"} by{" "}
                {h.changed_by}
              </li>
            ))}
          </ul>
        </details>
      )}
    </Box>
  );
}

function Concepts({ build }: { build: ChapterBuild }) {
  return (
    <details className="rounded-3xl border border-border bg-surface p-5 shadow-card">
      <summary className="cursor-pointer font-extrabold">Every concept, step by step</summary>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">Each concept&apos;s state in each step</caption>
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-fg">
              {["Concept", "Past questions", ...LAYERS.map((l) => l.name)].map((h) => (
                <th key={h} scope="col" className="p-2">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {build.concepts.map((c) => (
              <tr key={c.concept_id} className="border-b border-border">
                <th scope="row" className="p-2 text-left font-semibold">
                  {c.name}
                </th>
                <td className="p-2">{c.mcq + c.numeric}</td>
                {LAYERS.map((l) => {
                  const cell = c.layers[l.id];
                  if (!cell) return <td key={l.id} />;
                  const pill = <Pill tone={CELL_STATE[cell.state].tone}>{CELL_STATE[cell.state].label}</Pill>;
                  return (
                    <td key={l.id} className="p-2">
                      {cell.item_id ? <Link href={`/studio/items/${cell.item_id}`}>{pill}</Link> : pill}
                      {cell.rejected && <span className="block text-xs text-muted-fg">last draft rejected</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** One chapter's build (B47): six steps in order, each opening once faculty approve what it
 * needs. Ops and admin run them; faculty follow along and review in the queue. */
export function ChapterView({ id }: { id: string }) {
  const canRun = useCanRun();
  const found = useChapter(id);
  const runner = useRunner(id);
  if (found.isPending) return <Skeleton lines={8} />;
  if (found.isError) return <ErrorNote error={found.error} />;
  const build = found.data;
  const step = { build, runner, canRun };
  return (
    <section className="space-y-4">
      <Link href="/studio/chapters" className="inline-flex items-center gap-1 text-sm font-semibold text-muted-fg hover:text-fg">
        <ArrowLeft aria-hidden="true" className="size-4" />
        All chapters
      </Link>
      <h1 className="text-2xl font-extrabold tracking-tight">{build.name}</h1>
      <p className="flex flex-wrap items-center gap-2 text-sm text-muted-fg">
        <Puzzle aria-hidden="true" className="size-4" />
        {plural(build.concepts.length, "concept")} · model cost so far {usd(totalSpent(build))}
      </p>
      {!canRun && <p className="text-sm text-muted-fg">Running these steps needs the ops or admin role.</p>}
      <Box title="1. Concept content" about="Written for each concept, one kind at a time; each opens once the one before is approved.">
        <Layers of={[...CONTENT]} {...step} />
      </Box>
      <Vocabulary {...step} />
      <Box title="3. Misconceptions" about="The wrong ideas students hold about each concept, from real wrong options.">
        <Layers of={[...MISCONCEPTIONS]} {...step} />
      </Box>
      <Box title="4. Card parts" about="What a diagnostic card needs for each misconception. These three can run in any order.">
        <Layers of={[...CARD_PARTS]} {...step} />
      </Box>
      <Matching {...step} />
      <Compile {...step} />
      <Concepts build={build} />
    </section>
  );
}
