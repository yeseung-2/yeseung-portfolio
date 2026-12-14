import { defineCloudflareConfig } from "@opennextjs/cloudflare";
import staticAssetsIncrementalCache from "@opennextjs/cloudflare/overrides/incremental-cache/static-assets-incremental-cache";

// Only build-time shells are cached, read-only. Published content is fetched
// with no-store on every request, so no R2, KV or revalidation queue is needed.
export default defineCloudflareConfig({
  incrementalCache: staticAssetsIncrementalCache,
});
