"use client";

import { MathText } from "@/components/Math";
import { usePageImage } from "@/lib/api";
import { cn } from "@/lib/cn";
import { sourceOf } from "@/lib/studio";

/** What the draft was made from, beside the draft (§13): text, a page image, or a question's
 * options with the one under review marked. */
export function SourcePanel({ sourceRef }: { sourceRef: Record<string, unknown> | null | undefined }) {
  const source = sourceOf(sourceRef);
  return (
    <section aria-label="Source" className="space-y-2 rounded-3xl border border-border bg-surface p-5 shadow-card">
      <h2 className="text-xs font-extrabold uppercase tracking-wide text-primary">Source</h2>
      {"title" in source && source.title && <p className="text-sm font-medium">{source.title}</p>}
      {source.kind === "none" && <p className="text-sm text-muted-fg">No source was recorded for this draft.</p>}
      {source.kind === "text" && (
        <p className="whitespace-pre-wrap text-sm">
          <MathText text={source.text} />
        </p>
      )}
      {source.kind === "image" && (
        // A page image from storage (B11/B12); its size is unknown, so next/image is not used.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={source.url} alt={source.alt} className="max-w-full rounded-2xl border border-border" />
      )}
      {source.kind === "pages" && (
        <div className="space-y-3">
          {source.pages.map((p) => (
            <PageImage key={p} paperId={source.paperId} page={p} />
          ))}
        </div>
      )}
      {source.kind === "options" && (
        <div className="space-y-2 text-sm">
          <p>
            <MathText text={source.stem} />
          </p>
          <ol className="space-y-1">
            {source.options.map((o) => (
              <li
                key={o.label}
                data-highlight={o.label === source.highlight ? "true" : undefined}
                className={cn(
                  "rounded-md border p-2",
                  o.label === source.highlight ? "border-warning-border bg-warning-bg text-warning-fg" : "border-border",
                )}
              >
                <span className="font-medium">{o.label}.</span> <MathText text={o.text} />
                {o.label === source.highlight && <span className="ml-2 text-xs font-medium">Under review</span>}
              </li>
            ))}
          </ol>
        </div>
      )}
      {source.kind === "other" && (
        <pre className="overflow-x-auto whitespace-pre-wrap text-xs">{JSON.stringify(source.value, null, 2)}</pre>
      )}
    </section>
  );
}

/** One page of the paper the draft was read from (B12), fetched with the signed-in token. */
function PageImage({ paperId, page }: { paperId: string; page: number }) {
  const image = usePageImage(paperId, page);
  const alt = `${paperId}, page ${page}`;
  if (image.isError) return <p className="text-sm text-danger">Page {page} could not be loaded.</p>;
  if (!image.data) return <p className="text-sm text-muted-fg">Loading page {page}…</p>;
  return (
    <figure className="space-y-1">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={image.data} alt={alt} className="max-w-full rounded-2xl border border-border" />
      <figcaption className="text-xs text-muted-fg">Page {page}</figcaption>
    </figure>
  );
}
