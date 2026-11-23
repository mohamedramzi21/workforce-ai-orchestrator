import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Le proxy évite les problèmes CORS : le navigateur appelle /api/*, Vite relaie vers FastAPI.
const target = process.env.WAO_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target, changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, "") } },
  },
});
