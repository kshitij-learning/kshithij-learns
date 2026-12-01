import type { Provenance } from "@/lib/types";

/** "Why am I seeing this" (§9.3, §13): where the card came from and who stands behind it. */
export function WhyPanel({ provenance }: { provenance: Provenance }) {
  return (
    <details className="mt-4 rounded-md border border-border p-3 text-sm">
      <summary className="cursor-pointer font-medium">Why am I seeing this?</summary>
      <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted-fg">Content version</dt>
        <dd>
          <code>{provenance.content_version}</code>
          {provenance.fixture && " (practice fixture, not real exam content)"}
        </dd>
        {provenance.misconception_id && (
          <>
            <dt className="text-muted-fg">Misconception</dt>
            <dd>
              <code>{provenance.misconception_id}</code>
            </dd>
          </>
        )}
        {provenance.distractor_template_id != null && (
          <>
            <dt className="text-muted-fg">Distractor template</dt>
            <dd>{provenance.distractor_template_id}</dd>
          </>
        )}
        <dt className="text-muted-fg">Checked by</dt>
        <dd>
          {provenance.approved_by}
          {provenance.approved_at && `, ${provenance.approved_at}`}
        </dd>
      </dl>
    </details>
  );
}
