// The Cloud Run startup probe (Cloud Run reserves /healthz on run.app URLs; B09).
export function GET(): Response {
  return Response.json({ status: "ok" });
}
