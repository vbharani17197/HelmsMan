import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In Docker, /api is proxied to the backend service. The dev server proxies
// API calls so the SPA and API share an origin from the browser's view.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    proxy: {
      "/api": { target: process.env.VITE_API_TARGET || "http://backend:8000", changeOrigin: true },
    },
  },
});
