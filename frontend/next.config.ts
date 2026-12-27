import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? (process.env.VERCEL ? "" : "http://localhost:8000");
if (!backend) throw new Error("Set BACKEND_URL to the address of the Twiggy Genie API");

const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  // Compressing would hold back Genie's answer until it is complete. Vercel compresses
  // pages and scripts by itself, whatever this says.
  compress: false,
  // Browsers see a single website. So the session cookie stays HttpOnly and same-site, and the
  // backend can insist on requests from our own pages. /mcp is not forwarded: MCP clients use
  // the backend's own address.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend.replace(/\/+$/, "")}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
          {
            key: "Content-Security-Policy",
            value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'",
          },
        ],
      },
    ];
  },
};

export default config;
