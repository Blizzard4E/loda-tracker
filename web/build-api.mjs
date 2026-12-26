// api/share.js and its database driver in one file, so Vercel has nothing to install
import { build } from "esbuild";

await build({
  entryPoints: ["api/share.js"],
  outfile: "dist/api/share.mjs",
  bundle: true, minify: true, legalComments: "none",
  platform: "node", target: "node20", format: "esm",
  external: ["pg-native"],
  banner: { js: "import{createRequire}from'node:module';const require=createRequire(import.meta.url);" },
});
