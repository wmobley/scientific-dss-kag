import path from 'node:path';

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The interface is served by the API under /app (docs/design/2026-12-01-react-interface.md): every asset URL starts
// with /app/, and the build lands in the Python package so `pip install .` ships it. In development Vite serves the
// pages itself and proxies API paths to the local service (DSS_SERVICE_MODE=1 ... --port 8093), so the browser stays
// same-origin and the loopback development sign-in keeps working.
const API = process.env.DSS_API_URL ?? 'http://127.0.0.1:8093';

export default defineConfig({
  base: '/app/',
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      // Core-Styles' per-layer files and fonts (the whole bundles pull Roboto from Google Fonts, which the policy forbids).
      '@core': path.resolve(__dirname, './node_modules/@tacc/core-styles/dist'),
    },
  },
  server: {
    port: 5175,
    strictPort: true,
    proxy: Object.fromEntries(
      ['/me', '/domains', '/projects', '/auth-config', '/health'].map((p) => [p, { target: API, changeOrigin: false }]),
    ),
  },
  build: {
    outDir: path.resolve(__dirname, '../src/scientific_dss_kag/static/app'),
    emptyOutDir: true,
    sourcemap: false,
    // Everything the page needs is same-origin and fingerprinted; the Content Security Policy forbids inline scripts
    // and styles, so no inlining of small assets either.
    assetsInlineLimit: 0,
    rollupOptions: { output: { manualChunks: { vendor: ['react', 'react-dom', 'react-router-dom', '@tanstack/react-query'] } } },
  },
});
