import type { HTMLAttributes } from "react";

import { cn } from "@/lib/cn";

const TONES = {
  violet: "bg-primary-soft text-primary-soft-fg",
  lime: "bg-success-soft text-success-soft-fg",
  coral: "bg-danger-soft text-danger-soft-fg",
  amber: "bg-warning-bg text-warning-fg",
  ink: "bg-ink text-ink-fg",
  plain: "bg-muted text-muted-fg",
} as const;

export type Tone = keyof typeof TONES;

/** A small rounded label: status, kind, count. */
export function Pill({ tone = "violet", className, ...props }: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-bold whitespace-nowrap",
        TONES[tone],
        className,
      )}
      {...props}
    />
  );
}
