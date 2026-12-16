import {AnimatePresence, motion, MotionConfig} from 'motion/react';
import {BookOpen, Calculator, CalendarDays, ChartLine, ExternalLink, LayoutDashboard, ListChecks, PiggyBank, Target} from 'lucide-react';
import {type ComponentType, type MouseEvent, useEffect, useState} from 'react';
import {IDIOMA, T} from './i18n';
import {leerRuta, ruta, vistaDeHash, type VistaId} from './i18n/rutas';
import {cargarWeb, type Web} from './lib/datos';
import {escalonado} from './comp/ui';
import Inicio from './vistas/Inicio';
import Proximos from './vistas/Proximos';
import Acertamos from './vistas/Acertamos';
import Calculadora from './vistas/Calculadora';
import Ahorro from './vistas/Ahorro';
import Precision from './vistas/Precision';
import Backtest from './vistas/Backtest';
import Metodo from './vistas/Metodo';

type Vista = {id: VistaId; icono: ComponentType<{size?: number}>; C: ComponentType<{w: Web; ir: (id: VistaId) => void}>; hay?: (w: Web) => boolean};
const VISTAS: Vista[] = [
  {id: 'inicio', icono: LayoutDashboard, C: Inicio},
  {id: 'proximos', icono: CalendarDays, C: Proximos},
  {id: 'acertamos', icono: ListChecks, C: Acertamos, hay: w => !!w.acertamos},
  {id: 'calculadora', icono: Calculator, C: Calculadora},
  {id: 'ahorro', icono: PiggyBank, C: Ahorro, hay: w => !!w.oraculo},
  {id: 'precision', icono: Target, C: Precision, hay: w => !!w.precision},
  {id: 'backtest', icono: ChartLine, C: Backtest, hay: w => !!w.backtest},
  {id: 'metodo', icono: BookOpen, C: Metodo},
];

const otroIdioma = IDIOMA === 'en' ? 'es' : 'en';

/** Vista de la URL actual. Los enlaces antiguos (#/proximos) se cambian por su ruta real. */
function leerVista(): VistaId {
  const antigua = vistaDeHash(location.hash);
  if (antigua) history.replaceState(null, '', ruta(antigua, IDIOMA) + location.search);
  return leerRuta(location.pathname).vista;
}

/** Mantiene title, canonical y hreflang al navegar sin recargar (el HTML ya llega con los de su ruta). */
function actualizarCabeza(id: VistaId) {
  document.title = `${T.nav[id].nombre} · Pulso PVPC`;
  const poner = (sel: string, attr: string, r: string) =>
    document.querySelector(sel)?.setAttribute(attr, 'https://pulso-pvpc.netlify.app' + r);
  poner('link[rel=canonical]', 'href', ruta(id, IDIOMA));
  poner('meta[property="og:url"]', 'content', ruta(id, IDIOMA));
  poner('link[hreflang=es]', 'href', ruta(id, 'es'));
  poner('link[hreflang=en]', 'href', ruta(id, 'en'));
  poner('link[hreflang=x-default]', 'href', ruta(id, 'es'));
}

export default function App() {
  const [w, setW] = useState<Web | null>(null);
  const [error, setError] = useState(false);
  const [vista, setVista] = useState(leerVista);
  useEffect(() => { cargarWeb().then(setW).catch(() => setError(true)); }, []);
  useEffect(() => {
    const f = () => { setVista(leerVista()); window.scrollTo({top: 0}); };
    window.addEventListener('popstate', f); // también salta al cambiar el hash a mano
    return () => window.removeEventListener('popstate', f);
  }, []);
  const visibles = w ? VISTAS.filter(v => !v.hay || v.hay(w)) : VISTAS;
  const actual = visibles.find(v => v.id === vista) || visibles[0];
  const ir = (id: VistaId) => {
    if (id !== vista) history.pushState(null, '', ruta(id, IDIOMA));
    setVista(id); window.scrollTo({top: 0});
  };
  // clic normal: sin recargar; con Ctrl, rueda, etc. el enlace se comporta como siempre
  const alPulsar = (id: VistaId) => (e: MouseEvent) => {
    if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault(); ir(id);
  };
  useEffect(() => { actualizarCabeza(actual.id); }, [actual]);

  return (
    <MotionConfig reducedMotion="user">
      <div className="fondo" aria-hidden="true"><i /><i /><i /><i /></div>
      <div className="app">
        <aside className="lateral cristal" aria-label={T.app.navegacion}>
          <a className="marca" href={ruta('inicio', IDIOMA)} onClick={alPulsar('inicio')}><span className="latido" aria-hidden="true" />Pulso <b>PVPC</b></a>
          <p className="lateral-sub">{T.app.lema}</p>
          <nav>
            <ul>
              {visibles.map(v => (
                <li key={v.id}>
                  <a href={ruta(v.id, IDIOMA)} onClick={alPulsar(v.id)} aria-current={v === actual ? 'page' : undefined} className={v === actual ? 'activo' : ''}>
                    {v === actual && <motion.span layoutId="nav-activo" className="nav-fondo" transition={{type: 'spring', bounce: 0.18, duration: 0.5}} />}
                    <v.icono size={18} /><span className="nav-txt">{T.nav[v.id].nombre}</span><span className="nav-corto">{T.nav[v.id].corto}</span>
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          {w && (
            <div className="lateral-pie">
              <p className="mono">{T.app.actualizado(w.actualizado)}<br />{T.app.corte(w.corte)}</p>
              <a href={w.linkedin} target="_blank" rel="noopener" className="autor">
                <span className="avatar" aria-hidden="true">MP</span><span>{w.autor}<small>LinkedIn <ExternalLink size={11} /></small></span>
              </a>
            </div>
          )}
        </aside>
        <main className="contenido" id="contenido">
          <a className="idioma" href={ruta(actual.id, otroIdioma)} hrefLang={otroIdioma} lang={otroIdioma} aria-label={T.app.verOtroIdioma}>{T.app.otroIdioma}</a>
          {error && <p className="aviso">{T.app.errorDatos}</p>}
          {!w && !error && <div className="cargando" aria-live="polite"><span className="latido" />{T.app.cargando}</div>}
          {w && w.avisos.map(a => <p key={a} className="aviso">{a}</p>)}
          <AnimatePresence mode="wait">
            {w && (
              <motion.div key={actual.id} className="vista" variants={escalonado} initial="oculto" animate="visible"
                exit={{opacity: 0, y: -8, filter: 'blur(4px)', transition: {duration: 0.18}}}>
                <actual.C w={w} ir={ir} />
              </motion.div>
            )}
          </AnimatePresence>
          {w && <footer className="pie mono">{T.app.pie(w.autor)}</footer>}
        </main>
      </div>
    </MotionConfig>
  );
}
