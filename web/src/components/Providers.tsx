"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { AuthProvider } from "@/lib/auth";
import type { PublicConfig } from "@/lib/config";
import { authFor } from "@/lib/firebase";

export function Providers({ config, children }: { config: PublicConfig; children: ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1 } } }));
  const [auth] = useState(() => (typeof window === "undefined" ? null : authFor(config)));
  return (
    <QueryClientProvider client={client}>
      <AuthProvider config={config} auth={auth}>
        {children}
      </AuthProvider>
    </QueryClientProvider>
  );
}
