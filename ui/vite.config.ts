import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Khi phát triển: chạy scripts/ui/server.py ở cổng 8770, rồi `npm run dev`.
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": "/src" } },
  server: { proxy: { "/api": "http://127.0.0.1:8770" } },
  build: { chunkSizeWarningLimit: 1200 },
});
