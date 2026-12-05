import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// API_URL: where the TrueDate API runs (docker compose: http://api:8000).
// Default is 127.0.0.1, NOT "localhost": on Windows (and Node 17+ generally) "localhost" can resolve to
// IPv6 ::1 first, while uvicorn listens on IPv4 127.0.0.1 only, so every /api call fails and the UI
// sits on "Connecting to the TrueDate API...".
const api = process.env.API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: api,
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
        configure: (proxy) => {
          let warned = 0;
          proxy.on("error", (err, _req, res) => {
            if (Date.now() - warned > 10_000) {
              warned = Date.now();
              console.error(`\n[truedate] Can't reach the API at ${api} (${(err as NodeJS.ErrnoException).code ?? err.message}).\n` +
                "  Start it in another terminal (repo root):\n" +
                "    docker compose up -d mailpit\n" +
                "    uv run uvicorn truedate.api.app:create_app --factory --port 8000\n" +
                "  or set API_URL if it runs elsewhere, e.g.  API_URL=http://127.0.0.1:8000 npm run dev\n");
            }
            // answer instead of hanging, so the UI can show what's wrong
            const r = res as import("http").ServerResponse;
            if (r && !r.headersSent && typeof r.writeHead === "function") {
              r.writeHead(502, { "content-type": "application/json" });
              r.end(JSON.stringify({ detail: `TrueDate API unreachable at ${api}`, proxy_target: api }));
            }
          });
        },
      },
    },
  },
});
