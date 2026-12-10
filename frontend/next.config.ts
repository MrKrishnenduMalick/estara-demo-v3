import type { NextConfig } from "next";

// Exported as static files (out/) and served by a Render static site: no Node server to host.
// All data comes from the ESTARA API at NEXT_PUBLIC_API_URL.
const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  poweredByHeader: false,
  trailingSlash: true,
};

export default nextConfig;
