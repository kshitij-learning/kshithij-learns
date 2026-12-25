import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";

import { StudentShell } from "./StudentShell";

vi.mock("next/navigation", () => ({ usePathname: () => "/app/progress", useRouter: () => ({ replace: vi.fn() }) }));
vi.mock("@/components/Guarded", () => ({ Guarded: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock("@/components/Shell", () => ({
  Shell: ({ children, title }: { children: React.ReactNode; title: string }) => (
    <div>
      <h1>{title}</h1>
      {children}
    </div>
  ),
}));
vi.mock("@/lib/online", () => ({ useOnline: () => true }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ config: { tutorEnabled: true }, user: { uid: "u" }, token: async () => null }) }));
const GET = vi.fn();
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET }) }));

describe("StudentShell", () => {
  it("shows the nav, marks the current page, and the fixture banner from /v1/topics", async () => {
    GET.mockResolvedValue({
      data: { content_versions: ["mat-c-v1", "fixture-functions-domain-v2"], topics: [] },
      response: new Response(null, { status: 200 }),
    });
    const client = new QueryClient();
    render(
      <QueryClientProvider client={client}>
        <StudentShell>page</StudentShell>
      </QueryClientProvider>,
    );
    expect(screen.getByText("page")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Progress" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Topics" })).not.toHaveAttribute("aria-current");
    expect(await screen.findByText(/Practice content \(fixture\)/)).toBeInTheDocument();
    expect(GET).toHaveBeenCalledWith("/v1/topics");
    screen.getByRole("button", { name: "Ask the tutor" }).click();
    expect(await screen.findByRole("dialog", { name: "Tutor" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ask the tutor" })).toBeNull();
  });
});
