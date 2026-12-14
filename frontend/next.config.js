/** @type {import('next').NextConfig} */
const isStaticExport = process.env.NEXT_EXPORT === "1";

const nextConfig = {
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
