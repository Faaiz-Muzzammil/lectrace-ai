// The web app talks to one API, whose address is fixed at build time (NEXT_PUBLIC_API_URL).
const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const isLocalApi = /^https?:\/\/(localhost|127\.|\[::1\])/i.test(API_URL);
const isDev = process.env.NODE_ENV !== "production";

// What the browser may connect to. A hosted API is proxied under this site's own address (see
// rewrites below), so 'self' covers it; only an API on this machine is called directly.
const apiSource = isLocalApi ? ` ${API_URL}` : "";

// Everything the app loads is its own (fonts are self-hosted by next/font), apart from the API:
// JSON and downloads (connect-src) and lecture recordings (media-src). Next.js needs inline
// scripts for its bootstrap and the theme script in app/layout.tsx; the dev server also needs
// eval and a websocket for hot reload.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self'${apiSource}${isDev ? " ws: wss:" : ""}`,
  `media-src 'self' blob:${apiSource}`,
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
];

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  devIndicators: { position: "bottom-right" },
  // A school or office network may block the API host but allow this site. Serving the API under
  // /api here means the browser only ever needs one address.
  async rewrites() {
    return isLocalApi ? [] : [{ source: "/api/:path*", destination: `${API_URL}/api/:path*` }];
  },
  experimental: { proxyTimeout: 120_000 },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
