import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  base: "/static/ui/",
  plugins: [tailwindcss()],
  build: { outDir: "../static/ui", emptyOutDir: true },
});
