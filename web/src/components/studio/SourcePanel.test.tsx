import { fireEvent, render, screen } from "@testing-library/react";

import { EditForm } from "./EditForm";
import { SourcePanel } from "./SourcePanel";

const pages: Record<number, { data?: string; isError?: boolean }> = {
  10: { data: "blob:page-10" },
  11: {},
  12: { isError: true },
};
vi.mock("@/lib/api", () => ({ usePageImage: (_: string, page: number) => pages[page] }));

describe("SourcePanel", () => {
  it("shows source text with its maths", () => {
    render(<SourcePanel sourceRef={{ kind: "text", title: "NCERT 2.1", text: "Let $f(x) = x$" }} />);
    expect(screen.getByText("NCERT 2.1")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Source" }).querySelector("[data-math]")).not.toBeNull();
  });

  it("shows a page image, and says when there is no source", () => {
    const { rerender } = render(<SourcePanel sourceRef={{ kind: "image", url: "https://x.test/p1.png", alt: "Paper 1, page 4" }} />);
    expect(screen.getByRole("img", { name: "Paper 1, page 4" })).toHaveAttribute("src", "https://x.test/p1.png");
    rerender(<SourcePanel sourceRef={null} />);
    expect(screen.getByText("No source was recorded for this draft.")).toBeInTheDocument();
    rerender(<SourcePanel sourceRef={{ kind: "pdf", page: 2 }} />);
    expect(screen.getByText(/"page": 2/)).toBeInTheDocument();
  });
});

describe("SourcePanel pages", () => {
  it("shows each page of the paper, loading or failing one at a time", () => {
    render(<SourcePanel sourceRef={{ kind: "pages", title: "Physics, pages 10-12", paper_id: "JEE_APR26_4S2", pages: [10, 11, 12] }} />);
    expect(screen.getByText("Physics, pages 10-12")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "JEE_APR26_4S2, page 10" })).toHaveAttribute("src", "blob:page-10");
    expect(screen.getByText("Loading page 11…")).toBeInTheDocument();
    expect(screen.getByText("Page 12 could not be loaded.")).toBeInTheDocument();
  });
});

describe("EditForm", () => {
  it("edits numbers and true/false fields, and refuses a number that isn't one", () => {
    const onSave = vi.fn();
    render(<EditForm draft={{ weight: 1, live: false }} busy={false} onSave={onSave} onCancel={vi.fn()} />);
    fireEvent.click(screen.getByLabelText("live"));
    fireEvent.change(screen.getByLabelText("weight"), { target: { value: "" } });
    expect(screen.getByRole("alert")).toHaveTextContent("weight: enter a number");
    expect(screen.getByRole("button", { name: "Save and approve" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("weight"), { target: { value: "2.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save and approve" }));
    expect(onSave).toHaveBeenCalledWith({ weight: 2.5, live: true });
  });
});
