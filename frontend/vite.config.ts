import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const resolveInput = (path: string) =>
  decodeURIComponent(new URL(path, import.meta.url).pathname).replace(/^\/([A-Za-z]:\/)/, '$1')

export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    rolldownOptions: {
      input: {
        demo: resolveInput('./index.html'),
        editor: resolveInput('./editor.html'),
        harness: resolveInput('./harness.html'),
      },
    },
  },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8010' },
  },
})
