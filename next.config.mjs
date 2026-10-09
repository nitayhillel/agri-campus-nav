/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // The PWA is hand-rolled: public/manifest.webmanifest + public/sw.js
  // (registered from app/layout.tsx). No extra build plugins needed.
};

export default nextConfig;
