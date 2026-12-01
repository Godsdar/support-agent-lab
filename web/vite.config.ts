import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const bff = process.env.BFF_URL ?? "http://localhost:3000";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "dist/client",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: bff, changeOrigin: false },
      "/bff": { target: bff, changeOrigin: false },
    },
  },
  test: {
    include: ["src/**/*.test.ts", "server/**/*.test.ts"],
    environment: "node",
  },
});
