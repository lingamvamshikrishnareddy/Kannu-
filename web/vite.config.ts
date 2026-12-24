import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.PEHRIO_API ?? "http://localhost:8000";
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: api, ws: true } }, fs: { allow: [".."] } },
});
