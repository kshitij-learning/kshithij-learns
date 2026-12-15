import type { ButtonHTMLAttributes } from "react";

import { cn } from "@/lib/cn";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "soft" | "ghost" };

const VARIANTS = {
  primary: "bg-primary text-primary-fg shadow-card hover:bg-primary-hover active:translate-y-px",
  soft: "bg-primary-soft text-primary-soft-fg hover:bg-primary-soft/70",
  ghost: "text-fg hover:bg-muted",
} as const;

export function Button({ variant = "primary", className, ...props }: Props) {
  return (
    <button
      className={cn(
        "inline-flex h-10 items-center justify-center gap-2 rounded-full px-5 text-sm font-bold transition",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
        "disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none",
        VARIANTS[variant],
        className,
      )}
      {...props}
    />
  );
}
