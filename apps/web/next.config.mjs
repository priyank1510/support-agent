/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  eslint: { ignoreDuringBuilds: true },
  async rewrites() {
    // In dev, proxy /api and /health to the FastAPI service so the browser sees
    // one origin (no CORS preflight on the SSE POST, no cookie/host mismatch).
    const target = process.env.AGENT_API_PROXY_TARGET;
    if (!target) return [];
    return [
      { source: "/api/:path*", destination: `${target}/api/:path*` },
      { source: "/health", destination: `${target}/health` },
    ];
  },
};

export default nextConfig;
