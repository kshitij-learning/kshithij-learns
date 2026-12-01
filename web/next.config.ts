import type { NextConfig } from "next";

// Baseline §13, §14 (B40). "standalone" gives a self-contained server for the Cloud Run image.
// Nothing environment-specific is read here: the API URL and the sign-in config are read at
// request time (src/lib/config.ts), so one image serves every environment.
const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
};

export default config;
