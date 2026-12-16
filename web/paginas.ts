// Plugin de Vite: un HTML por ruta e idioma (proximos.html, en/proximos.html…) con su lang, title,
// canonical y hreflang, para que las URLs directas y la vista previa al compartir salgan en su idioma.
import type {Plugin} from 'vite';
import {en} from './src/i18n/en';
import {es} from './src/i18n/es';
import {leerRuta, ruta, VISTAS_ID, type Idioma, type VistaId} from './src/i18n/rutas';

const SITIO = 'https://pulso-pvpc.netlify.app';
const DIC = {es, en};

function cabeza(html: string, idioma: Idioma, id: VistaId): string {
  const {meta, nav} = DIC[idioma];
  const url = (i: Idioma) => SITIO + ruta(id, i);
  const valores: Record<string, string> = {
    LANG: idioma, TITULO: id === 'inicio' ? meta.titulo : `${nav[id].nombre} · Pulso PVPC`,
    DESCRIPCION: meta.descripcion, OG: meta.og, LOCALE: meta.locale, LOCALE_ALT: DIC[idioma === 'es' ? 'en' : 'es'].meta.locale,
    URL: url(idioma), URL_ES: url('es'), URL_EN: url('en'), NOSCRIPT: meta.noscript,
    IMAGEN: `${SITIO}/assets/${idioma === 'en' ? 'og-en' : 'og'}.png`,
  };
  return html.replace(/%%(\w+)%%/g, (_, k: string) => valores[k]);
}

export function paginas(): Plugin {
  return {
    name: 'paginas-por-idioma',
    transformIndexHtml: {
      order: 'post',
      handler(html, ctx) { // en desarrollo, según la URL pedida; en el build se hace abajo, una vez por ruta
        if (!ctx.server) return html;
        const {idioma, vista} = leerRuta((ctx.originalUrl ?? '/').split(/[?#]/)[0]);
        return cabeza(html, idioma, vista);
      },
    },
    generateBundle: {
      order: 'post',
      handler(_, bundle) {
        const base = bundle['index.html'];
        if (base?.type !== 'asset') throw new Error('falta index.html');
        const html = String(base.source);
        for (const idioma of ['es', 'en'] as const) for (const id of VISTAS_ID) {
          const fuente = cabeza(html, idioma, id);
          const fileName = `${idioma === 'en' ? 'en/' : ''}${id === 'inicio' ? 'index' : id}.html`;
          if (fileName === 'index.html') base.source = fuente;
          else this.emitFile({type: 'asset', fileName, source: fuente});
          // /en sin barra final y /en/ con ella: las dos sirven el HTML inglés sin redirigir
          if (fileName === 'en/index.html') this.emitFile({type: 'asset', fileName: 'en.html', source: fuente});
        }
      },
    },
  };
}
