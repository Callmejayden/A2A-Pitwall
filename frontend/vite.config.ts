import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      input: { demo: 'index.html', editor: 'editor.html', harness: 'harness.html' },
    },
  },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8010' },
  },
})
