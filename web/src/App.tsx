import {AnimatePresence, motion, MotionConfig} from 'motion/react';
import {BookOpen, Calculator, CalendarDays, ChartLine, ExternalLink, LayoutDashboard, ListChecks, PiggyBank, Target} from 'lucide-react';
import {type ComponentType, useEffect, useState} from 'react';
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

type Vista = {id: string; nombre: string; corto: string; icono: ComponentType<{size?: number}>; C: ComponentType<{w: Web; ir: (id: string) => void}>; hay?: (w: Web) => boolean};
const VISTAS: Vista[] = [
  {id: 'inicio', nombre: 'Resumen', corto: 'Hoy', icono: LayoutDashboard, C: Inicio},
  {id: 'proximos', nombre: 'Próximos días', corto: 'Días', icono: CalendarDays, C: Proximos},
  {id: 'acertamos', nombre: '¿Acertamos?', corto: 'Aciertos', icono: ListChecks, C: Acertamos, hay: w => !!w.acertamos},
  {id: 'calculadora', nombre: 'Calculadora', corto: 'Calcular', icono: Calculator, C: Calculadora},
  {id: 'ahorro', nombre: 'Ahorro', corto: 'Ahorro', icono: PiggyBank, C: Ahorro, hay: w => !!w.oraculo},
  {id: 'precision', nombre: 'Precisión', corto: 'Precisión', icono: Target, C: Precision, hay: w => !!w.precision},
  {id: 'backtest', nombre: 'Backtest', corto: 'Backtest', icono: ChartLine, C: Backtest, hay: w => !!w.backtest},
  {id: 'metodo', nombre: 'Método', corto: 'Método', icono: BookOpen, C: Metodo},
];

const leerHash = () => {
  try { return decodeURIComponent(location.hash.replace(/^#\/?/, '')) || 'inicio'; } catch { return 'inicio'; }
};

export default function App() {
  const [w, setW] = useState<Web | null>(null);
  const [error, setError] = useState(false);
  const [vista, setVista] = useState(leerHash);
  useEffect(() => { cargarWeb().then(setW).catch(() => setError(true)); }, []);
  useEffect(() => {
    const f = () => { setVista(leerHash()); window.scrollTo({top: 0}); };
    window.addEventListener('hashchange', f);
    return () => window.removeEventListener('hashchange', f);
  }, []);
  const visibles = w ? VISTAS.filter(v => !v.hay || v.hay(w)) : VISTAS;
  const actual = visibles.find(v => v.id === vista) || visibles[0];
  const ir = (id: string) => { location.hash = '/' + id; };
  useEffect(() => { document.title = `${actual.nombre} · Pulso PVPC`; }, [actual]);

  return (
    <MotionConfig reducedMotion="user">
      <div className="fondo" aria-hidden="true"><i /><i /><i /><i /></div>
      <div className="app">
        <aside className="lateral cristal" aria-label="Navegación">
          <a className="marca" href="#/inicio"><span className="latido" aria-hidden="true" />Pulso <b>PVPC</b></a>
          <p className="lateral-sub">Precio de la luz</p>
          <nav>
            <ul>
              {visibles.map(v => (
                <li key={v.id}>
                  <a href={`#/${v.id}`} aria-current={v === actual ? 'page' : undefined} className={v === actual ? 'activo' : ''}>
                    {v === actual && <motion.span layoutId="nav-activo" className="nav-fondo" transition={{type: 'spring', bounce: 0.18, duration: 0.5}} />}
                    <v.icono size={18} /><span className="nav-txt">{v.nombre}</span><span className="nav-corto">{v.corto}</span>
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          {w && (
            <div className="lateral-pie">
              <p className="mono">Actualizado {w.actualizado}<br />corte {w.corte} (peninsular)</p>
              <a href={w.linkedin} target="_blank" rel="noopener" className="autor">
                <span className="avatar" aria-hidden="true">MP</span><span>{w.autor}<small>LinkedIn <ExternalLink size={11} /></small></span>
              </a>
            </div>
          )}
        </aside>
        <main className="contenido" id="contenido">
          {error && <p className="aviso">No se han podido cargar los datos. Inténtalo de nuevo en unos minutos.</p>}
          {!w && !error && <div className="cargando" aria-live="polite"><span className="latido" />Cargando datos…</div>}
          {w && w.avisos.map(a => <p key={a} className="aviso">{a}</p>)}
          <AnimatePresence mode="wait">
            {w && (
              <motion.div key={actual.id} className="vista" variants={escalonado} initial="oculto" animate="visible"
                exit={{opacity: 0, y: -8, filter: 'blur(4px)', transition: {duration: 0.18}}}>
                <actual.C w={w} ir={ir} />
              </motion.div>
            )}
          </AnimatePresence>
          {w && <footer className="pie mono">Hecho por {w.autor} · Python, LightGBM, React · Datos de OMIE, REE y Open-Meteo</footer>}
        </main>
      </div>
    </MotionConfig>
  );
}
