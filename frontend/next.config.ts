import type { NextConfig } from "next";

// STATIC_EXPORT=1 builds the GitHub Pages site (plain files in out/, Python runs in the browser).
// NEXT_PUBLIC_BASE_PATH is the repository path Pages serves the site under, e.g. /handong_test.
const staticExport = process.env.STATIC_EXPORT === "1";
const basePath = process.env.NEXT_PUBLIC_BASE_PATH || undefined;

const nextConfig: NextConfig = {
  ...(staticExport ? { output: "export", trailingSlash: true, images: { unoptimized: true } } : {}),
  basePath,
  // new on every build, so browsers fetch the new worker after a deploy instead of a cached one
  env: { NEXT_PUBLIC_BUILD_ID: String(Date.now()) },
};

export default nextConfig;
