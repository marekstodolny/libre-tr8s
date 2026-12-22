import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Relative base => the built site works at any path on GitHub Pages
// (user.github.io/, user.github.io/repo/, or a project subfolder).
export default defineConfig({
  base: "./",
  plugins: [react()],
});
