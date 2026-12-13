import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  base: './',
  plugins: [vue()],
  server: { proxy: { '/api': 'http://127.0.0.1:8530' } },
  build: {
    rollupOptions: { output: { manualChunks: id => id.includes('/node_modules/ol/') ? 'openlayers' : undefined } },
  },
})
