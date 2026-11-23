import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Optional photo backdrop: used only when public/bg.jpg exists.
const hasBackdropPhoto = existsSync(fileURLToPath(new URL("./public/bg.jpg", import.meta.url)));

export default defineConfig({
  plugins: [react()],
  define: { __HAS_BG_PHOTO__: JSON.stringify(hasBackdropPhoto) },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:8787", changeOrigin: false },
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom", "@tanstack/react-query"],
          charts: ["recharts"],
        },
      },
    },
  },
});
