import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { serviceWorker } from './serviceWorker'

export default defineConfig({
  plugins: [react(), {
    name: 'krikbuzz-pwa',
    apply: 'build',
    enforce: 'post',
    generateBundle(_options, bundle) {
      const files = ['/index.html', '/manifest.webmanifest', '/icons/icon-192.png', '/icons/icon-512.png', '/icons/maskable-512.png',
        ...Object.keys(bundle).filter(file => file.startsWith('assets/')).map(file => `/${file}`)];
      this.emitFile({ type: 'asset', fileName: 'sw.js', source: serviceWorker(files, Date.now().toString(36)) });
    },
  }],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/ws': { target: 'ws://127.0.0.1:8000', ws: true },
    },
  },
})
