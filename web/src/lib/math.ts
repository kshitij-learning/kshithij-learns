// Stored text with LaTeX between $...$ (inline) or $$...$$ (display), as the cards and
// questions carry it (B29: balanced LaTeX). \$ is a literal dollar sign.
import katex from "katex";

export type Segment = { kind: "text" | "inline" | "display"; value: string };

export function split(source: string): Segment[] {
  const out: Segment[] = [];
  let text = "";
  let i = 0;
  const flush = () => {
    if (text) out.push({ kind: "text", value: text });
    text = "";
  };
  while (i < source.length) {
    if (source.startsWith("\\$", i)) {
      text += "$";
      i += 2;
      continue;
    }
    if (source[i] === "$") {
      const display = source.startsWith("$$", i);
      const open = display ? 2 : 1;
      const close = source.indexOf(display ? "$$" : "$", i + open);
      if (close === -1) {
        text += source.slice(i); // unbalanced: shown as typed, never dropped
        break;
      }
      flush();
      out.push({ kind: display ? "display" : "inline", value: source.slice(i + open, close) });
      i = close + open;
      continue;
    }
    text += source[i];
    i += 1;
  }
  flush();
  return out;
}

/** KaTeX HTML for one formula. Bad LaTeX renders as a marked error, never a crash, and
 * KaTeX's `trust` stays off, so no formula can carry a link or script. */
export function render(latex: string, display: boolean): string {
  return katex.renderToString(latex, {
    displayMode: display,
    throwOnError: false,
    trust: false,
    strict: "ignore",
    maxExpand: 1000,
    output: "htmlAndMathml",
  });
}
