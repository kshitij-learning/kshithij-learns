import type { ReactNode } from "react";

/** A titled table in a card; `empty` is said in its place when there are no rows. */
export function Table({
  title,
  heads,
  empty,
  rows,
}: {
  title: string;
  heads: readonly string[];
  empty: string;
  rows: readonly { key: string; cells: readonly ReactNode[] }[];
}) {
  return (
    <div className="overflow-x-auto rounded-3xl border border-border bg-surface p-2 shadow-card">
      <table className="w-full border-collapse text-sm">
        <caption className="px-2 pt-2 pb-1 text-left font-extrabold">{title}</caption>
        <thead>
          <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
            {heads.map((h) => (
              <th key={h} scope="col" className="p-2">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={heads.length} className="p-2 text-muted-fg">
                {empty}
              </td>
            </tr>
          )}
          {rows.map((r) => (
            <tr key={r.key} className="border-b border-border align-top">
              {r.cells.map((c, i) => (
                <td key={heads[i]} className="p-2">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
