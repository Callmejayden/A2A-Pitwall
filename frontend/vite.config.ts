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
        team: resolveInput('./team.html'),
        workflows: resolveInput('./workflows.html'),
        editor: resolveInput('./editor.html'),
        harness: resolveInput('./harness.html'),
      },
    },
  },
  server: {
    proxy: { '/api/workflows': 'http://127.0.0.1:8011', '/api': 'http://127.0.0.1:8010' },
  },
})
