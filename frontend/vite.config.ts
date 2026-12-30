import { defineConfig } from "vitest/config";
import { loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import {
  DEFAULT_BACKEND_URL,
  DEFAULT_FRONTEND_HOST,
  DEFAULT_FRONTEND_PORT,
  createDataStackProxyMiddleware,
} from "./server/proxy.ts";

export default defineConfig(({ mode }) => {
  // Server-only env load (never injected into client bundle; no VITE_ secrets).
  const env = loadEnv(mode, process.cwd(), "");
  const backendUrl = env.DATASTACK_BACKEND_URL || process.env.DATASTACK_BACKEND_URL || DEFAULT_BACKEND_URL;
  const apiKey = env.DATASTACK_API_KEY || process.env.DATASTACK_API_KEY;
  const rawHost = env.DATASTACK_FRONTEND_HOST || process.env.DATASTACK_FRONTEND_HOST || DEFAULT_FRONTEND_HOST;
  const rawPort = env.DATASTACK_FRONTEND_PORT || process.env.DATASTACK_FRONTEND_PORT;
  const port = rawPort ? Number(rawPort) : DEFAULT_FRONTEND_PORT;
  const frontendHost = rawHost === "localhost" || rawHost === "::1" ? rawHost : DEFAULT_FRONTEND_HOST;

  const proxyMiddleware = createDataStackProxyMiddleware({
    backendUrl,
    apiKey,
    frontendHost,
    frontendPort: Number.isInteger(port) && port >= 1 && port <= 65535 ? port : DEFAULT_FRONTEND_PORT,
  });

  return {
    plugins: [
      react(),
      tailwindcss(),
      {
        name: "datastack-secure-local-proxy",
        configureServer(server) {
          server.middlewares.use((req, res, next) => {
            void proxyMiddleware(req, res, next);
          });
        },
        configurePreviewServer(server) {
          server.middlewares.use((req, res, next) => {
            void proxyMiddleware(req, res, next);
          });
        },
      },
    ],
    // Strictly forbid exposing any non-VITE_ environment variables to the browser bundle.
    envPrefix: "VITE_",
    server: {
      host: frontendHost,
      port: Number.isInteger(port) && port >= 1 && port <= 65535 ? port : DEFAULT_FRONTEND_PORT,
      strictPort: true,
    },
    preview: {
      host: frontendHost,
      port: Number.isInteger(port) && port >= 1 && port <= 65535 ? port : DEFAULT_FRONTEND_PORT,
      strictPort: true,
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/test/setup.ts"],
      css: false,
    },
  };
});
