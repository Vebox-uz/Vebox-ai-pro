import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Local dev proxies API + WebSocket traffic to the engine so the browser only
// ever talks to relative same-origin URLs (CORS stays locked to ai.vebox.uz).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const engine = env.ENGINE_URL || "http://127.0.0.1:7860";

  return {
    plugins: [react()],
    server: {
      host: true, // accept any host (preview environments proxy in)
      port: 5173,
      allowedHosts: true,
      proxy: {
        "/api": { target: engine, changeOrigin: true },
        "/health": { target: engine, changeOrigin: true },
        "/ready": { target: engine, changeOrigin: true },
        "/ws": { target: engine, ws: true, changeOrigin: true },
      },
    },
    build: {
      sourcemap: false,
      chunkSizeWarningLimit: 900,
    },
  };
});
