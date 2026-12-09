import {animate, motion, useInView, useReducedMotion} from 'motion/react';
import {type ReactNode, useEffect, useId, useRef, useState} from 'react';
import {num, valido} from '../lib/datos';

const EASE = [0.22, 0.8, 0.2, 1] as const;

// Contenedor de vista: hijos Cristal entran escalonados
export const escalonado = {
  oculto: {},
  visible: {transition: {staggerChildren: 0.07, delayChildren: 0.05}},
};
const tarjeta = {
  oculto: {opacity: 0, y: 16, scale: 0.985, filter: 'blur(6px)'},
  visible: {opacity: 1, y: 0, scale: 1, filter: 'blur(0px)', transition: {duration: 0.6, ease: EASE}},
};

export function Cristal({children, className = '', as = 'div', acento = false, ...rest}:
  {children: ReactNode; className?: string; as?: 'div' | 'section' | 'li'; acento?: boolean} & Record<string, unknown>) {
  const M = motion[as];
  return <M variants={tarjeta} className={`cristal ${acento ? 'acento' : ''} ${className}`} {...rest}>{children}</M>;
}

export function Cabecera({kicker, titulo, children}: {kicker: string; titulo: ReactNode; children?: ReactNode}) {
  return (
    <motion.header variants={tarjeta} className="cabecera">
      <p className="kicker">{kicker}</p>
      <h1>{titulo}</h1>
      {children && <p className="lead">{children}</p>}
    </motion.header>
  );
}

/** Número que cuenta hasta su valor al entrar en pantalla. */
export function Cuenta({valor, dec = 1, sufijo = ''}: {valor: number | null | undefined; dec?: number; sufijo?: string}) {
  const ref = useRef<HTMLSpanElement>(null);
  const visto = useInView(ref, {once: true, margin: '-10% 0px'});
  const quieto = useReducedMotion();
  const [v, setV] = useState(valido(valor) ? (quieto ? valor : 0) : NaN);
  const previo = useRef(0);
  useEffect(() => {
    if (!valido(valor)) { setV(NaN); return; }
    if (!visto || quieto) { if (quieto) setV(valor); return; }
    const c = animate(previo.current, valor, {duration: 1.1, ease: EASE, onUpdate: setV});
    previo.current = valor;
    return () => c.stop();
  }, [valor, visto, quieto]);
  return <span ref={ref} className="cuenta">{valido(v) ? num(v, dec) : '—'}{sufijo}</span>;
}

/** Anillo de progreso (0..1). */
export function Anillo({frac, color = 'var(--azul)', grosor = 9, children}:
  {frac: number; color?: string; grosor?: number; children?: ReactNode}) {
  const quieto = useReducedMotion();
  const f = Math.max(0, Math.min(1, valido(frac) ? frac : 0));
  return (
    <div className="anillo">
      <svg viewBox="0 0 120 120" aria-hidden="true">
        <circle cx="60" cy="60" r="52" className="pista" strokeWidth={grosor} />
        <motion.circle cx="60" cy="60" r="52" className="valor" strokeWidth={grosor} stroke={color}
          style={{filter: `drop-shadow(0 0 8px ${color})`}}
          initial={{pathLength: quieto ? f : 0}} animate={{pathLength: f}}
          transition={{duration: quieto ? 0 : 1.4, ease: EASE, delay: 0.15}} />
      </svg>
      <div className="anillo-txt">{children}</div>
    </div>
  );
}

/** Mini gráfico de línea con área (valores en orden). */
export function Sparkline({valores, color = 'var(--azul)', alto = 44, marca}:
  {valores: (number | null)[]; color?: string; alto?: number; marca?: number}) {
  const id = useId().replace(/:/g, '');
  const v = valores.filter(valido);
  if (v.length < 2) return null;
  const lo = Math.min(...v), hi = Math.max(...v), W = 200, n = valores.length;
  const pts = valores.map((x, i) => valido(x) ? [i / (n - 1) * W, alto - 3 - (x - lo) / (hi - lo || 1) * (alto - 6)] : null)
    .filter(Boolean) as number[][];
  const d = 'M' + pts.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' L');
  return (
    <svg className="sparkline" viewBox={`0 0 ${W} ${alto}`} preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stopColor={color} stopOpacity=".35" /><stop offset="1" stopColor={color} stopOpacity="0" />
      </linearGradient></defs>
      <path d={`${d} L${W},${alto} L0,${alto} Z`} fill={`url(#${id})`} />
      <motion.path d={d} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke"
        initial={{pathLength: 0}} whileInView={{pathLength: 1}} viewport={{once: true}}
        transition={{duration: 1.2, ease: EASE}} />
      {marca !== undefined && valido(valores[marca]) && (
        <line x1={marca / (n - 1) * W} x2={marca / (n - 1) * W} y1="0" y2={alto} className="sparkline-marca" />
      )}
    </svg>
  );
}

export function Kpi({icono, etiqueta, children, pie, color, chip, className = ''}:
  {icono: ReactNode; etiqueta: string; children: ReactNode; pie?: ReactNode; color?: string; chip?: ReactNode; className?: string}) {
  return (
    <Cristal className={`kpi ${className}`} style={color ? {'--kpi': color} : undefined}>
      <div className="kpi-cab"><span className="kpi-icono" aria-hidden="true">{icono}</span>
        <span className="kpi-etq">{etiqueta}</span>{chip && <span className="chip-suave">{chip}</span>}</div>
      <div className="kpi-valor">{children}</div>
      {pie && <div className="kpi-pie">{pie}</div>}
    </Cristal>
  );
}

export function Segmentos<T extends string | number>({opciones, valor, onCambio, etiqueta}:
  {opciones: {v: T; t: string}[]; valor: T; onCambio: (v: T) => void; etiqueta: string}) {
  const id = useId();
  return (
    <div className="segmentos" role="group" aria-label={etiqueta}>
      {opciones.map(o => (
        <button key={String(o.v)} type="button" aria-pressed={o.v === valor} onClick={() => onCambio(o.v)}>
          {o.v === valor && <motion.span layoutId={`seg-${id}`} className="seg-fondo" transition={{type: 'spring', bounce: 0.2, duration: 0.45}} />}
          <span className="seg-txt">{o.t}</span>
        </button>
      ))}
    </div>
  );
}

/** Barra horizontal animada (0..1). */
export function BarraH({frac, color = 'var(--azul)'}: {frac: number; color?: string}) {
  return (
    <span className="barra-h"><motion.i style={{background: color}} initial={{scaleX: 0}} whileInView={{scaleX: Math.max(0.02, frac)}}
      viewport={{once: true}} animate={{scaleX: Math.max(0.02, frac)}} transition={{duration: 0.9, ease: EASE}} /></span>
  );
}
