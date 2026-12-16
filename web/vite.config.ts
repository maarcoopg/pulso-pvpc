import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import {paginas} from './paginas';

// La app se compila dentro de site/ (lo publica Netlify). site/data/*.json lo genera
// `python -m pulso.site` cada día; site/assets/ahorro.js y hoy.js son la lógica compartida
// con los tests de paridad, se cargan como scripts clásicos.
export default defineConfig(({command}) => ({
  base: '/',
  plugins: [react(), paginas()],
  publicDir: command === 'serve' ? '../site' : false,
  build: {
    outDir: '../site',
    emptyOutDir: false,
    assetsDir: 'app',
    chunkSizeWarningLimit: 900,
  },
}));
