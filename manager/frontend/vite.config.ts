import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  base: "/static/ui/",
  resolve: { tsconfigPaths: true },
  plugins: [tailwindcss()],
  build: {
    outDir: "../static/ui",
    emptyOutDir: true,
    rolldownOptions: { input: ["index.html", "live.html"] },
  },
});
