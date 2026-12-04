import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";
import { fileURLToPath, URL } from "node:url";

// `--mode prototype` emits one self-contained HTML file (fonts and code inlined)
// so the design prototype can be shared as a single link.
// The same policy the production web server sends (infra/caddy/common.caddy), so browser tests run under it.
const CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'";

export default defineConfig(({ mode }) => ({
  plugins: [react(), ...(mode === "prototype" ? [viteSingleFile()] : [])],
  // The prototype is opened as a file/link (relative paths); the real app is served from the site root.
  base: mode === "prototype" ? "./" : "/",
  server: { port: 5173, proxy: { "/api": { target: process.env.API_URL ?? "http://127.0.0.1:8000", changeOrigin: false } } },
  preview: { port: 4174, headers: mode === "prototype" ? {} : { "Content-Security-Policy": CSP }, proxy: { "/api": { target: process.env.API_URL ?? "http://127.0.0.1:8000", changeOrigin: false } } },
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: mode === "prototype" ? "dist-prototype" : "dist",
    assetsInlineLimit: mode === "prototype" ? 100_000_000 : 4096,
  },
  test: { environment: "jsdom", globals: true },
}));
