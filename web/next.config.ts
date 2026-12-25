import type { NextConfig } from "next";

// Baseline §13, §14 (B40). "standalone" gives a self-contained server for the Cloud Run image.
// Nothing environment-specific is read here: the API URL and the sign-in config are read at
// request time (src/lib/config.ts), so one image serves every environment.
const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  // B52. Scripts are not restricted: Next.js writes inline ones, and phone sign-in loads
  // Google's reCAPTCHA; the rest of the policy costs nothing.
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        {
          key: "Content-Security-Policy",
          value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'",
        },
        { key: "Strict-Transport-Security", value: "max-age=31536000" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
    },
  ],
};

export default config;
