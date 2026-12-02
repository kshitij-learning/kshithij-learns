// The tutor's stream (B32, §6.3) read in the browser (B43): Server-Sent Events over a
// fetch POST (EventSource cannot POST or send a token). A message is never resent: a retry
// could spend the student's daily count twice, so a failure is shown, not retried.

export type TutorEvent =
  | { event: "conversation"; data: { conversation_id: string } }
  | { event: "progress"; data: { tool: string; label: string } }
  | { event: "answer"; data: { text: string } }
  | { event: "citations"; data: { ids: string[] } }
  | { event: "done"; data: { outcome: Outcome; message_id: number; cost_usd?: string } }
  | { event: "error"; data: { code: string; message: string } };

export type Outcome = "answered" | "declined" | "blocked" | "limit" | "budget" | "fallback";

/** Splits a stream of text into events; a chunk may end mid-event, so the remainder waits. */
export class SseParser {
  private buffer = "";

  push(chunk: string): TutorEvent[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const out: TutorEvent[] = [];
    let end: number;
    while ((end = this.buffer.indexOf("\n\n")) !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      try {
        out.push({ event, data: JSON.parse(data.join("\n")) } as TutorEvent);
      } catch {
        // a malformed event is skipped, never fatal
      }
    }
    return out;
  }
}

export class TutorFailure extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
  ) {
    super(code);
  }
}

/** Sends one message and hands each event to `onEvent` as it arrives. */
export async function send(
  text: string,
  conversationId: string | null,
  token: () => Promise<string | null>,
  onEvent: (e: TutorEvent) => void,
  signal?: AbortSignal,
  base = typeof window === "undefined" ? "" : window.location.origin,
): Promise<void> {
  const bearer = await token();
  let response: Response;
  try {
    response = await fetch(`${base}/api/v1/tutor/messages`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        accept: "text/event-stream",
        ...(bearer ? { authorization: `Bearer ${bearer}` } : {}),
      },
      body: JSON.stringify(conversationId ? { text, conversation_id: conversationId } : { text }),
      signal,
    });
  } catch (e) {
    if (signal?.aborted) return;
    void e;
    throw new TutorFailure(0, "offline");
  }
  if (!response.ok || !response.body) {
    const body = (await response.json().catch(() => ({}))) as { code?: string };
    throw new TutorFailure(response.status, body.code ?? `http_${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      for (const e of parser.push(decoder.decode(value, { stream: true }))) onEvent(e);
    }
  } catch {
    if (signal?.aborted) return;
    throw new TutorFailure(0, "stream_broken");
  }
}

export type Chip = { id: string; label: string; href: string | null };

/** A citation as the student sees it: a plain label, and a page to open where there is one. */
export function chip(id: string, topicOf: (concept: string) => string | null = () => null): Chip {
  const [kind, ref = ""] = id.split(/:(.*)/s, 2) as [string, string?];
  switch (kind) {
    case "answer":
      return { id, label: "Your answer", href: `/app/report/${encodeURIComponent(ref)}` };
    case "card":
      return { id, label: "Your report card", href: null };
    case "gap":
      return { id, label: "Your gaps", href: "/app/progress" };
    case "concept":
      return {
        id,
        label: "About this concept",
        href: `/app/practice/${encodeURIComponent(topicOf(ref) ?? ref)}`,
      };
    case "misconception":
      return { id, label: "A common mistake", href: null };
    case "probe":
      return { id, label: "Quick check", href: null };
    default:
      return { id, label: "Source", href: null };
  }
}

/** One chip per page: two citations of the same answer show once. */
export function chips(ids: string[]): Chip[] {
  const seen = new Set<string>();
  return ids
    .map((id) => chip(id))
    .filter((c) => {
      const key = `${c.label}|${c.href}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
}

const FAILURES: Record<string, string> = {
  tutor_busy: "Wait for the tutor's reply to your last message.",
  offline: "You seem to be offline. Your message wasn't sent.",
  stream_broken: "The connection dropped before the reply finished.",
  unauthenticated: "Your session has ended. Sign in again.",
  not_found: "The tutor isn't available right now.",
};

export function failureText(e: unknown): string {
  if (e instanceof TutorFailure) {
    if (FAILURES[e.code]) return FAILURES[e.code] as string;
    if (e.status === 401) return FAILURES.unauthenticated as string;
    if (e.status === 404 || e.status === 503) return FAILURES.not_found as string;
  }
  return "Something went wrong. Try again.";
}
