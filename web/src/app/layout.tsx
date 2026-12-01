import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import "./globals.css";

import { Providers } from "@/components/Providers";
import { publicConfig } from "@/lib/config";

// Rendered per request, so the environment's sign-in config is read at run time.
export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Kshitij", description: "JEE Main practice" };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers config={publicConfig()}>{children}</Providers>
      </body>
    </html>
  );
}
