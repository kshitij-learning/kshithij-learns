/** The wordmark: a lime "k" on a violet tile, the name, then the surface as a pill. */
export function Brand({ title }: { title: string }) {
  return (
    <span className="flex items-center gap-2" aria-label={`Kshitij · ${title}`} role="img">
      <span
        aria-hidden="true"
        className="flex size-8 items-center justify-center rounded-xl bg-[#6d28d9] text-base font-extrabold text-[#d9f99d] shadow-card"
      >
        k
      </span>
      <span className="text-lg font-extrabold tracking-tight">Kshitij</span>
      <span className="rounded-full bg-primary-soft px-2.5 py-0.5 text-xs font-bold text-primary-soft-fg">{title}</span>
    </span>
  );
}
