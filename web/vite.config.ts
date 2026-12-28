/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // While developing, send every request that starts with /api to the FastAPI back end.
  // The browser only ever talks to localhost:5173, so there is no cross-origin (CORS) problem.
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8001',
    },
  },
  // Settings for the tests (npm test)
  test: {
    environment: 'jsdom', // a fake browser, so components can be drawn without opening one
    setupFiles: './src/test/setup.ts', // runs before every test file
  },
})
