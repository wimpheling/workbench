import { defineConfig } from "vite";
import solidPlugin from "vite-plugin-solid";

export default defineConfig({
  plugins: [solidPlugin()],
  server: {
    port: 5174,
    proxy: {
      "/api": "http://127.0.0.1:8004",
    },
  },
  build: {
    target: "esnext",
  },
  test: {
    environment: "node",
  },
} as never);
