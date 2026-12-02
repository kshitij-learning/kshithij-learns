import { render, screen } from "@testing-library/react";

import { FixtureBanner, isFixture } from "@/components/FixtureBanner";

describe("FixtureBanner", () => {
  it("shows on fixture content and names the version", () => {
    render(<FixtureBanner version="fixture-functions-domain-v2" />);
    expect(screen.getByRole("status")).toHaveTextContent("Practice content (fixture)");
    expect(screen.getByRole("status")).toHaveTextContent("fixture-functions-domain-v2");
  });

  it("stays hidden on real content or before the version is known", () => {
    for (const version of ["2026-05-math-v3", null, undefined]) {
      const { container } = render(<FixtureBanner version={version} />);
      expect(container).toBeEmptyDOMElement();
    }
    expect(isFixture("real-fixture-v1")).toBe(false);
  });
});
