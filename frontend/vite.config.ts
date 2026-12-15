import { publicPages } from "./public-pages.ts";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // Синтетические контуры не подхватывают локальные dotenv-файлы оператора.
  envDir:
    process.env.PEAKFLOW_LOCAL_REVIEW === "1" || process.env.PEAKFLOW_E2E === "1"
      ? false
      : ".",
  plugins: [react(), publicPages()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api":
        process.env.PEAKFLOW_E2E === "1"
          ? "http://127.0.0.1:8001"
          : "http://127.0.0.1:8000",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.tsx"],
  },
});
