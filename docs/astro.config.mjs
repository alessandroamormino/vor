import { defineConfig, passthroughImageService } from "astro/config";
import starlight from "@astrojs/starlight";

// site/base come from the environment so the Pages URL is never hard-coded (see .github/workflows/docs.yml).
export default defineConfig({
  site: process.env.DOCS_SITE ?? "http://localhost:4321",
  base: process.env.DOCS_BASE ?? "/",
  // sharp is stubbed (LGPL libvips); images are served as-is.
  image: { service: passthroughImageService() },
  integrations: [
    starlight({
      title: "vor",
      sidebar: [
        { label: "Contributing", items: [{ autogenerate: { directory: "contributing" } }] },
        { label: "Architecture decisions", items: [{ autogenerate: { directory: "adr" } }] },
      ],
    }),
  ],
});
