/** Shown on every screen that serves fixture content (B29 decision 1), so nobody mistakes
 * the hand-written practice set for real exam content. */
export function isFixture(version: string | null | undefined): boolean {
  return Boolean(version?.startsWith("fixture-"));
}

export function FixtureBanner({ version }: { version: string | null | undefined }) {
  if (!isFixture(version)) return null;
  return (
    <div role="status" className="border-b border-warning-border bg-warning-bg px-4 py-2 text-sm text-warning-fg">
      <strong>Practice content (fixture).</strong> These questions were written to test the app.
      They are not past-paper questions. Version: <code>{version}</code>
    </div>
  );
}
