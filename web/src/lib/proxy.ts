// The same-origin proxy to the API (B40 decision 2): the browser calls /api/v1/..., the web
// server forwards to KSHITIJ_API_URL/v1/..., so there is no CORS to configure. Only the
// headers the API uses go in, and only those the app reads come back.

const REQUEST_HEADERS = ["authorization", "content-type", "accept", "idempotency-key"];
const RESPONSE_HEADERS = [
  "content-type",
  "cache-control", // the tutor's stream says no-cache (B43)
  "x-content-version",
  "server-timing",
  "www-authenticate",
  "retry-after",
];

/** null for a path that would climb out of /v1: fetch resolves "." and ".." segments. */
export function targetUrl(api: string, path: readonly string[], search: string): string | null {
  const safe = path.map((p) => encodeURIComponent(decodeURIComponent(p)));
  if (safe.some((p) => p === "." || p === "..")) return null;
  return `${api}/v1/${safe.join("/")}${search}`;
}

export function pick(headers: Headers, names: readonly string[]): Headers {
  const out = new Headers();
  for (const name of names) {
    const value = headers.get(name);
    if (value !== null) out.set(name, value);
  }
  return out;
}

export async function forward(
  request: Request,
  api: string,
  path: readonly string[],
  send: typeof fetch = fetch,
): Promise<Response> {
  const url = new URL(request.url);
  const target = targetUrl(api, path, url.search);
  if (target === null) return Response.json({ code: "not_found" }, { status: 404 });
  const hasBody = !["GET", "HEAD"].includes(request.method);
  let upstream: Response;
  try {
    upstream = await send(target, {
      method: request.method,
      headers: pick(request.headers, REQUEST_HEADERS),
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json(
      { code: "api_unreachable", detail: "The API could not be reached." },
      { status: 502 },
    );
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: pick(upstream.headers, RESPONSE_HEADERS),
  });
}
