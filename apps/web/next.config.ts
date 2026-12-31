import type { NextConfig } from "next";

const api = process.env.API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // Every screen behind sign-in is a client view of the API, so nothing here is worth caching on the server.
  // Cache Components also keeps left-behind routes mounted, which would leave exam timers running.
  cacheComponents: false,
  output: "standalone",
  poweredByHeader: false,
  devIndicators: false, // no round "N" button while developing; errors still open their own window
  turbopack: {
    // The project root has a package-lock.json of its own (Neon's tools), which Next.js would take for the root of
    // this app and then build into .next/standalone/apps/web, where the Dockerfile does not look. Vercel sets its own.
    ...(process.env.VERCEL ? {} : { root: __dirname }),
    rules: { "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" } },
  },
  // With two services in one project, Vercel answers 404 for /_next/image. The pictures are small WebP files, so they go out as they are.
  images: { unoptimized: Boolean(process.env.VERCEL) },
  experimental: { proxyTimeout: 180_000 }, // explanations from a language model can be slow
  // The browser only ever talks to this origin, so the session cookie stays first-party.
  // On Vercel, vercel.json sends /api to the "api" service before Next.js sees the request.
  async rewrites() {
    if (process.env.VERCEL && !process.env.API_URL) return [];
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
  async headers() {
    return [
      // the rendered graphics rarely change, and the landing page alone uses 72 of them
      ...(process.env.NODE_ENV === "production" ? [{ source: "/art/:path*", headers: [{ key: "Cache-Control", value: "public, max-age=604800, stale-while-revalidate=2592000" }] }] : []),
      {
        source: "/((?!api/).*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
