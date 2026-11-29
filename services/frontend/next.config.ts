import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Создаёт .next/standalone с минимальным server.js — образ копирует его
  // вместо node_modules. См. services/frontend/Dockerfile.
  output: "standalone",
  reactStrictMode: true,
  poweredByHeader: false,
};

export default nextConfig;
