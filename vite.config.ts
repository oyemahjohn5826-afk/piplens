import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: process.env.VITE_BASE || '/',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
    watch: {
      ignored: ['**/data/**', '**/exports/**', '**/mt5_reports/**', '**/screenshots/**', '**/.tmp/**', '**/.chrome_qa/**', '**/tests/**', '**/__pycache__/**', '**/backups/**', '**/*.TMP', '**/*~*', '**/*.log'],
    },
  },
  build: { outDir: 'dist', sourcemap: false, chunkSizeWarningLimit: 1800 },
})
