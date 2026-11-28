import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'

// https://vite.dev/config/
// The built pages are served by the back end under /consumers/ (also behind a reverse proxy).
// The dev server is optional: set VITE_DEV_PROXY_TARGET to forward /consumers/api to a running service.
const devProxyTarget = process.env.VITE_DEV_PROXY_TARGET

export default defineConfig({
  base: '/consumers/',
  plugins: [vue()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
      '@locales': path.resolve(__dirname, '../locales')
    }
  },
  server: {
    port: 3000,
    proxy: devProxyTarget
      ? {
          '/consumers/api': {
            target: devProxyTarget,
            changeOrigin: true,
            secure: false
          }
        }
      : undefined
  }
})
