import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

// In development, /api is passed to the FastAPI service (in Docker, nginx does the same).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  server: { proxy: { "/api": process.env.API_URL ?? "http://localhost:8000" } },
  preview: { proxy: { "/api": process.env.API_URL ?? "http://localhost:8000" } },
})
