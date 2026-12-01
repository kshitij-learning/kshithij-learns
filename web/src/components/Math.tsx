import { render, split } from "@/lib/math";

/** Text with its formulas rendered by KaTeX from the stored LaTeX (§13). */
export function MathText({ text, className }: { text: string; className?: string }) {
  return (
    <span className={className}>
      {split(text).map((s, i) =>
        s.kind === "text" ? (
          <span key={i}>{s.value}</span>
        ) : (
          <span
            key={i}
            data-math={s.kind}
            // KaTeX escapes the formula and `trust` is off (lib/math.ts).
            dangerouslySetInnerHTML={{ __html: render(s.value, s.kind === "display") }}
          />
        ),
      )}
    </span>
  );
}
