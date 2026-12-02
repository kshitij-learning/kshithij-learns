// Shared by the Studio's component tests: a review item, API replies and a query client.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";

import type { ItemDetail } from "@/lib/studio";

export const ok = (data: unknown, status = 200) => ({ data, response: new Response(null, { status }) });
export const refused = (code: string, status: number, detail?: string) => ({
  error: { code, detail },
  response: new Response(null, { status }),
});

export function detail(over: Partial<ItemDetail> = {}): ItemDetail {
  return {
    item_id: "11111111-1111-1111-1111-111111111111",
    kind: "demo_review",
    subject: "Mathematics",
    layer: null,
    scope_type: null,
    scope_id: null,
    concept_id: "FIX.MAT.FUNC.DOMAIN",
    entity_type: "question_option",
    entity_id: "FIX_Q08:B",
    draft: { statement: "Uses $x > 0$", why_held: "" },
    source_ref: {
      kind: "options",
      title: "FIX_Q08, option B",
      stem: "Domain of $\\sqrt{x}$?",
      options: [
        { label: "A", text: "$x \\ge 0$" },
        { label: "B", text: "$x > 0$" },
      ],
      highlight: "B",
    },
    flags: [{ code: "why_held_missing", message: "The draft has no why_held; add one before approving." }],
    final: null,
    state: "pending",
    version: 1,
    submitted_by: "demo-seed",
    created_at: "2026-12-02T10:00:00Z",
    decided_by: null,
    decided_at: null,
    actions: [],
    ...over,
  };
}

export function withClient(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) };
}
