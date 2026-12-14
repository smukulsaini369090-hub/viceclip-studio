/** @type {import('next').NextConfig} */
const isStaticExport = process.env.NEXT_EXPORT === "1";
const isDev = process.env.NODE_ENV === "development";

const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: http://127.0.0.1:8000 http://localhost:8000 https:",
  "media-src 'self' blob: http://127.0.0.1:8000 http://localhost:8000 https:",
  "font-src 'self' data:",
  "connect-src 'self' http://127.0.0.1:8000 http://localhost:8000 https: ws://127.0.0.1:8000 wss:",
  "frame-ancestors 'none'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

const nextConfig = {
  poweredByHeader: false,
  reactStrictMode: false,
  images: { unoptimized: true },
  ...(isStaticExport
    ? {
        output: "export",
      }
    : {
        async headers() {
          return [
            {
              source: "/(.*)",
              headers: [
                { key: "Content-Security-Policy", value: contentSecurityPolicy },
                { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
                { key: "X-Content-Type-Options", value: "nosniff" },
                { key: "X-Frame-Options", value: "DENY" },
                { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
                { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
              ],
            },
          ];
        },
        async rewrites() {
          return [
            {
              source: "/api/:path*",
              destination: "http://127.0.0.1:8000/api/:path*",
            },
            {
              source: "/output/:path*",
              destination: "http://127.0.0.1:8000/output/:path*",
            },
            {
              source: "/cache/:path*",
              destination: "http://127.0.0.1:8000/cache/:path*",
            },
          ];
        },
      }),
};

module.exports = nextConfig;
