import { defineConfig } from "vite";

// Vite runs the app while you develop it (npm run dev) and packs it into plain
// files for publishing (npm run build).
//
// base "./" makes links relative, so the built site works from any web host
// and from any folder on it.
export default defineConfig({ base: "./" });
