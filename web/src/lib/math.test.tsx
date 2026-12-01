import { render as mount, screen } from "@testing-library/react";

import { MathText } from "@/components/Math";
import { render, split } from "@/lib/math";

describe("split", () => {
  it("separates text, inline and display maths", () => {
    expect(split("Find $x$ if $$x^2=4$$.")).toEqual([
      { kind: "text", value: "Find " },
      { kind: "inline", value: "x" },
      { kind: "text", value: " if " },
      { kind: "display", value: "x^2=4" },
      { kind: "text", value: "." },
    ]);
  });

  it("keeps an escaped dollar and shows unbalanced maths as typed", () => {
    expect(split("costs \\$5")).toEqual([{ kind: "text", value: "costs $5" }]);
    expect(split("bad $x+1")).toEqual([{ kind: "text", value: "bad $x+1" }]);
    expect(split("")).toEqual([]);
  });
});

describe("render", () => {
  it("renders LaTeX to KaTeX HTML with MathML", () => {
    const html = render("\\log_{0.5} t \\ge 0", false);
    expect(html).toContain("katex");
    expect(html).toContain("<math");
    expect(render("x", true)).toContain("katex-display");
  });

  it("renders bad LaTeX as a marked error instead of throwing", () => {
    const html = render("\\frac{1}{", false);
    expect(html).toContain("katex-error");
  });

  it("never lets a formula carry a link or script", () => {
    // With `trust` off KaTeX refuses \href: it shows the command as an error, and the source
    // survives only as escaped text in the MathML annotation.
    const html = render("\\href{javascript:alert(1)}{x}", false);
    expect(html).not.toMatch(/<a\b|href=/);
    expect(render("<script>alert(1)</script>", false)).not.toContain("<script>");
  });
});

describe("MathText", () => {
  it("renders a question with its maths", () => {
    const { container } = mount(<MathText text="If $\log_{0.5} t \ge 0$, which is true?" />);
    expect(screen.getByText("If", { exact: false })).toBeInTheDocument();
    expect(container.querySelector('[data-math="inline"] .katex')).not.toBeNull();
  });
});
