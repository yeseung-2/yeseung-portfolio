import type { NextConfig } from "next";

const apiOrigin = (
  process.env.PORTFOLIO_CONTENT_API_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

// OpenNext 1.21 hangs on every page with Cache Components (workerd timers,
// opennextjs-cloudflare PR 1318). No route uses "use cache" and content is read
// with no-store after connection(), so the Workers build only loses the static shell.
const cacheComponents = process.env.CLOUDFLARE_BUILD !== "1";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents,
  partialPrefetching: cacheComponents,
  // Batch publishing runs one AuraDB transaction per document and passes 30 seconds.
  experimental: { proxyTimeout: 300_000 },
  async rewrites() {
    return [{ source: "/backend/:path*", destination: `${apiOrigin}/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
