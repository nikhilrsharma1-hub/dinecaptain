import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";
import { fileURLToPath, URL } from "node:url";

// `--mode prototype` emits one self-contained HTML file (fonts and code inlined)
// so the design prototype can be shared as a single link.
export default defineConfig(({ mode }) => ({
  plugins: [react(), ...(mode === "prototype" ? [viteSingleFile()] : [])],
  base: "./",
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: mode === "prototype" ? "dist-prototype" : "dist",
    assetsInlineLimit: mode === "prototype" ? 100_000_000 : 4096,
  },
  test: { environment: "jsdom", globals: true },
}));
