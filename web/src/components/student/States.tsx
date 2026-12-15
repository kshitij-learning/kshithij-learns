"use client";

import { message } from "@/lib/errors";
import { useOnline } from "@/lib/online";

export function OfflineBanner() {
  const online = useOnline();
  if (online) return null;
  return (
    <div role="alert" className="bg-danger-soft px-4 py-2 text-center text-sm font-semibold text-danger-soft-fg">
      You are offline. Answers can&apos;t be sent until you reconnect.
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  return (
    <p role="alert" className="rounded-2xl border border-danger/30 bg-danger-soft p-4 font-medium text-danger-soft-fg">
      {message(error)}
    </p>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading" className="space-y-2">
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="h-4 animate-pulse rounded-full bg-muted" style={{ width: `${100 - (i % 3) * 15}%` }} />
      ))}
    </div>
  );
}
