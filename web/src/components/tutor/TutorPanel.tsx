"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { MathText } from "@/components/Math";
import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useOnline } from "@/lib/online";
import { chips, failureText, type Outcome, send, type TutorEvent } from "@/lib/tutor";

import { useTutor } from "./TutorContext";

type Turn = {
  role: "student" | "tutor";
  text: string;
  progress: string[];
  citations: string[];
  outcome: Outcome | null;
  failure: string | null;
  pending: boolean;
};

const MAX = 1000;
const key = (uid: string) => `kshitij.tutor.${uid}`;

function store(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

function TutorTurn({ turn }: { turn: Turn }) {
  if (turn.role === "student") {
    return <p className="ml-10 rounded-3xl rounded-br-md bg-primary p-3 px-4 text-sm font-medium text-primary-fg">{turn.text}</p>;
  }
  // A cap or a guard ends in the server's own fixed reply, which says what happened.
  return (
    <div
      className="mr-6 space-y-2 rounded-3xl rounded-bl-md border border-border bg-surface p-3 px-4 text-sm shadow-card"
      data-testid="tutor-turn"
      data-outcome={turn.outcome ?? undefined}
    >
      {turn.pending && !turn.text && (
        <ul className="space-y-1 text-muted-fg" aria-label="What the tutor is doing">
          {(turn.progress.length ? turn.progress : ["Thinking"]).map((p, i) => (
            <li key={i}>{p}…</li>
          ))}
        </ul>
      )}
      {turn.text && <MathText text={turn.text} className="block leading-relaxed" />}
      {turn.failure && (
        <p role="alert" className="text-danger">
          {turn.failure}
        </p>
      )}
      {turn.citations.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label="Sources">
          {chips(turn.citations).map((c) => (
            <li key={c.id}>
              {c.href ? (
                <Link href={c.href} className="rounded-full bg-primary-soft px-2.5 py-0.5 text-xs font-bold text-primary-soft-fg hover:underline">
                  {c.label}
                </Link>
              ) : (
                <span className="rounded-full bg-muted px-2.5 py-0.5 text-xs font-bold text-muted-fg">{c.label}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The tutor (§13 "tutor panel"; B43): a side panel on desktop, a full sheet on a phone. */
export function TutorPanel() {
  const { isOpen, prefill, close } = useTutor();
  const { user, token } = useAuth();
  const api = useApi();
  const online = useOnline();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversation, setConversation] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const uid = user?.uid ?? "anonymous";

  // The conversation lasts for the browser session; its history comes back from the server.
  useEffect(() => {
    if (!isOpen) return;
    const saved = store()?.getItem(key(uid)) ?? null;
    if (!saved || saved === conversation) return;
    setConversation(saved);
    void api
      .GET("/v1/tutor/conversations/{conversation_id}", { params: { path: { conversation_id: saved } } })
      .then(({ data }) => {
        if (!data) return;
        setTurns(
          data.messages.map((m) => ({
            role: m.role === "student" ? "student" : "tutor",
            text: m.text,
            progress: [],
            citations: m.citations,
            outcome: (m.outcome as Outcome | null) ?? null,
            failure: null,
            pending: false,
          })),
        );
      })
      .catch(() => undefined);
  }, [isOpen, uid, api, conversation]);

  useEffect(() => {
    if (isOpen && prefill) setText(prefill);
  }, [isOpen, prefill]);

  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    if (!isOpen) abort.current?.abort();
  }, [isOpen]);

  useEffect(() => {
    log.current?.scrollTo?.({ top: log.current.scrollHeight });
  }, [turns]);

  const update = useCallback((change: (t: Turn) => Turn) => {
    setTurns((all) => [...all.slice(0, -1), change(all[all.length - 1] as Turn)]);
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    setText("");
    setBusy(true);
    const empty = { progress: [], citations: [], outcome: null, failure: null };
    setTurns((all) => [
      ...all,
      { role: "student", text: message, pending: false, ...empty },
      { role: "tutor", text: "", pending: true, ...empty },
    ]);
    abort.current = new AbortController();
    const onEvent = (e: TutorEvent) => {
      switch (e.event) {
        case "conversation":
          setConversation(e.data.conversation_id);
          store()?.setItem(key(uid), e.data.conversation_id);
          break;
        case "progress":
          update((t) => ({ ...t, progress: [...t.progress, e.data.label] }));
          break;
        case "answer":
          update((t) => ({ ...t, text: t.text + e.data.text }));
          break;
        case "citations":
          update((t) => ({ ...t, citations: e.data.ids }));
          break;
        case "done":
          update((t) => ({ ...t, outcome: e.data.outcome, pending: false }));
          break;
        case "error":
          update((t) => ({ ...t, failure: e.data.message, pending: false }));
          break;
      }
    };
    try {
      await send(message, conversation, token, onEvent, abort.current.signal);
    } catch (e) {
      update((t) => ({ ...t, failure: failureText(e), pending: false }));
    } finally {
      update((t) => (t.pending && !t.text && !t.failure ? { ...t, pending: false, failure: failureText(null) } : { ...t, pending: false }));
      setBusy(false);
    }
  }

  function restart() {
    abort.current?.abort();
    store()?.removeItem(key(uid));
    setConversation(null);
    setTurns([]);
  }

  if (!isOpen) return null;
  return (
    <aside
      role="dialog"
      aria-label="Tutor"
      className="fixed inset-0 z-50 flex flex-col bg-bg sm:inset-y-3 sm:right-3 sm:left-auto sm:w-[420px] sm:overflow-hidden sm:rounded-3xl sm:border sm:border-border sm:shadow-pop"
    >
      <header className="flex items-center justify-between bg-ink px-4 py-3 text-ink-fg">
        <h2 className="flex items-center gap-2 font-extrabold">
          <Sparkles aria-hidden="true" className="size-4" />
          Tutor
        </h2>
        <span className="flex gap-1">
          <Button variant="ghost" onClick={restart} disabled={busy} className="text-ink-fg hover:bg-white/10">
            New conversation
          </Button>
          <Button variant="ghost" onClick={close} aria-label="Close the tutor" className="text-ink-fg hover:bg-white/10">
            ✕
          </Button>
        </span>
      </header>
      <div ref={log} className="flex-1 space-y-3 overflow-y-auto p-4" role="log" aria-live="polite">
        {turns.length === 0 && (
          <p className="rounded-3xl border border-dashed border-border-strong bg-surface p-4 text-sm text-muted-fg">
            Ask about your own practice: why an answer was wrong, what your gaps mean, or what to revise.
          </p>
        )}
        {turns.map((t, i) => (
          <TutorTurn key={i} turn={t} />
        ))}
      </div>
      <form onSubmit={submit} className="space-y-2 border-t border-border bg-surface p-3">
        <label htmlFor="tutor-text" className="sr-only">
          Your question
        </label>
        <textarea
          id="tutor-text"
          value={text}
          maxLength={MAX}
          rows={2}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          disabled={busy || !online}
          placeholder={online ? "Ask the tutor…" : "You're offline"}
          className="w-full resize-none rounded-2xl border border-border-strong bg-bg p-3 text-sm focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring"
        />
        <div className="flex items-center justify-between text-xs text-muted-fg">
          <span>
            {text.length}/{MAX}
          </span>
          <Button type="submit" disabled={busy || !online || !text.trim()}>
            {busy ? "Waiting…" : "Send"}
          </Button>
        </div>
      </form>
    </aside>
  );
}
