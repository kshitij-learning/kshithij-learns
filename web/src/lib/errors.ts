// Every API failure as one type, with the stable code the API sends (§12, RFC 9457), and
// the plain-language message a student sees for it (B42).

export class ApiFailure extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    detail?: string,
  ) {
    super(detail ?? code);
  }
  /** No answer from the server at all: the connection, not the request, failed. */
  get network(): boolean {
    return this.status === 0;
  }
}

const MESSAGES: Record<string, string> = {
  offline: "You seem to be offline. Check your connection and try again.",
  api_unreachable: "The server can't be reached right now. Try again in a moment.",
  no_content: "There is no practice content available yet.",
  no_questions: "This topic has no questions to practise yet.",
  not_found: "That could not be found.",
  already_answered: "You have already answered this.",
  test_finished: "This chapter test is finished, so it takes no more answers.",
  test_not_finished: "Finish the chapter test to see this card.",
  invalid_answer: "That answer doesn't fit this question.",
  not_in_test: "That question is not part of this test.",
  idempotency_conflict: "That answer was already sent differently. Reload and try again.",
  no_student_profile: "This account has no student profile yet.",
  unauthenticated: "Your session has ended. Sign in again.",
  forbidden: "This account can't open that.",
};

export function message(error: unknown): string {
  if (error instanceof ApiFailure) {
    if (MESSAGES[error.code]) return MESSAGES[error.code] as string;
    if (error.status === 401) return MESSAGES.unauthenticated as string;
    if (error.status === 403) return MESSAGES.forbidden as string;
    if (error.status >= 500) return "Something went wrong on our side. Try again in a moment.";
  }
  return "Something went wrong. Try again.";
}

/** Reads an openapi-fetch result, throwing an ApiFailure for anything but success. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<{ data: T; response: Response }> {
  let result: { data?: T; error?: unknown; response: Response };
  try {
    result = await call;
  } catch {
    throw new ApiFailure(0, "offline");
  }
  const { data, error, response } = result;
  if (response.ok && data !== undefined) return { data, response };
  const body = (error ?? {}) as { code?: string; detail?: unknown };
  const detail = typeof body.detail === "string" ? body.detail : undefined;
  throw new ApiFailure(response.status, body.code ?? `http_${response.status}`, detail);
}

/** Sends with the same Idempotency-Key until the server answers (B42 decision 3): a retry
 * after a dropped connection can never record a second answer. Server errors are final. */
export async function withRetry<T>(
  send: () => Promise<T>,
  attempts = 3,
  wait: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
): Promise<T> {
  for (let i = 1; ; i += 1) {
    try {
      return await send();
    } catch (e) {
      if (!(e instanceof ApiFailure && e.network) || i >= attempts) throw e;
      await wait(500 * i);
    }
  }
}

export function idempotencyKey(): string {
  return crypto.randomUUID();
}
