import { defineConfig } from "vite";
import preact from "@preact/preset-vite";

// The build goes into the Python package, so `pip install` users get the UI without Node.
export default defineConfig({
  plugins: [preact()],
  base: "./",
  build: { outDir: "../src/local_verdict/web", emptyOutDir: true, sourcemap: false },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
