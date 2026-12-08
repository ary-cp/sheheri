import type { NextConfig } from "next";

// Where the API lives. NEXT_PUBLIC_* values are fixed into the build, so a build
// without it talks to http://localhost:8000 (each visitor's own computer).
const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000/api").trim().replace(/\/+$/, "");
let apiOrigin = "";
try {
  apiOrigin = new URL(apiBase).origin;
} catch {
  throw new Error(`NEXT_PUBLIC_API_BASE_URL is not a valid URL: ${apiBase}`);
}
if (process.env.NODE_ENV === "production") {
  const local = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(new URL(apiOrigin).hostname);
  if (!process.env.NEXT_PUBLIC_API_BASE_URL) {
    console.warn("\n  NEXT_PUBLIC_API_BASE_URL is not set: this build will call http://localhost:8000/api, which only works on this computer.\n");
  } else if (!local && apiOrigin.startsWith("http://")) {
    console.warn(`\n  NEXT_PUBLIC_API_BASE_URL is plain http (${apiOrigin}): an https site cannot call it, and the session cookie would travel unencrypted.\n`);
  }
}

const mediaHosts = ["https://res.cloudinary.com", "https://images.unsplash.com",
  ...(process.env.NEXT_PUBLIC_MEDIA_HOSTS ?? "").split(",").map(host => host.trim()).filter(Boolean).map(host => `https://${host}`)];
const mapHost = "https://tiles.openfreemap.org";
// `next dev` evaluates code for hot reload and talks to it over a websocket.
const dev = process.env.NODE_ENV === "development";

// The page may run scripts and styles only from itself (Next.js and styled-jsx
// need inline ones), talk only to the API and the map tiles, show images only
// from itself, the API and the media hosts, and never be framed by another
// site (one-tap actions such as block, vote and sign out cannot be clickjacked).
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  `img-src 'self' data: blob: ${apiOrigin} ${mediaHosts.join(" ")}`,
  "font-src 'self' data:",
  `connect-src 'self' ${apiOrigin} ${mapHost}${dev ? " ws: wss:" : ""}`,
  "worker-src 'self' blob:",
  "manifest-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  `form-action 'self' ${apiOrigin}`,
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  devIndicators: false,
  distDir: 'build',
  poweredByHeader: false,
  images: {
    unoptimized: true,
    remotePatterns: [
      { protocol: "https", hostname: "images.unsplash.com" },
    ],
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: contentSecurityPolicy },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), payment=(), usb=(), geolocation=(self)" },
        ],
      },
    ];
  },
};

export default nextConfig;
