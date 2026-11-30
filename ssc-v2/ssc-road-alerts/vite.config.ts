import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

// Build for the CleanSight website (`--mode embedded`): the website's CSP forbids external stylesheets/fonts, so the Google Fonts
// @import of styles.css is dropped (the page falls back to the system font). Other modes are unchanged.
const dropExternalFont: Plugin = {
  name: 'drop-external-font',
  enforce: 'pre',
  transform(code, id) {
    if (id.split('?')[0].endsWith('/src/styles.css')) return code.replace(/@import url\('https:\/\/fonts\.googleapis\.com[^)]*\);?/, '');
    return null;
  },
};

export default defineConfig(({ mode }) => ({
  plugins: [react(), ...(mode === 'embedded' ? [dropExternalFont] : [])],
  server: { port: 5174, strictPort: true, proxy: { '/api': { target: 'http://127.0.0.1:8010', changeOrigin: true } } },
}));
