import {motion} from 'motion/react';
import {useMemo, useState} from 'react';
import {Area, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {Cabecera, Cristal, Cuenta, Sparkline} from '../comp/ui';
import {diaMadrid, horaMadrid, num, valido, type Web} from '../lib/datos';

export default function Proximos({w}: {w: Web}) {
  const p = w.proximos;
  const datos = useMemo(() => p.serie.map(s => ({
    ms: Date.parse(s.t), pub: s.tipo === 'publicado' ? s.v : null, est: s.tipo === 'estimado' ? s.v : null,
    banda: s.tipo === 'estimado' && valido(s.lo) && valido(s.hi) ? [s.lo, s.hi] : null,
  })), [p.serie]);
  const lunes = datos.filter(d => horaMadrid(d.ms) === '00').map(d => d.ms);

  return (
    <>
      <Cabecera kicker="01 · Próximos días" titulo={p.titulo}>{p.lead}</Cabecera>
      <Cristal className="tarjeta-graf">
        <div className="tarjeta-cab"><h3>Precio mayorista por hora</h3>
          <div className="leyenda">{p.d1_publicado && <span><i className="tinta" />Publicado</span>}
            <span><i className="azul" />Pronóstico</span><span><i className="banda" />Franja del {w.nominal} %</span></div></div>
        <div className="grafico" style={{height: 300}}>
          <ResponsiveContainer>
            <ComposedChart data={datos} margin={{top: 10, right: 8, bottom: 0, left: 0}}>
              <XAxis dataKey="ms" type="number" scale="time" domain={['dataMin', 'dataMax']} ticks={lunes}
                tickFormatter={diaMadrid} tickLine={false} axisLine={false} />
              <YAxis tickLine={false} axisLine={false} width={44} unit="" />
              <Tooltip content={({active, payload}) => {
                if (!active || !payload?.length) return null;
                const d = payload[0].payload as (typeof datos)[number];
                const v = d.pub ?? d.est;
                return <div className="tooltip"><b>{diaMadrid(d.ms)} · {horaMadrid(d.ms)}:00</b>{num(v, 1)} €/MWh
                  {d.banda && <small>franja {num(d.banda[0], 0)}–{num(d.banda[1], 0)}</small>}</div>;
              }} />
              <Area dataKey="banda" stroke="none" fill="var(--azul)" fillOpacity={0.18} isAnimationActive animationDuration={1200} connectNulls={false} />
              <Line dataKey="pub" stroke="var(--tinta)" strokeWidth={2} dot={false} animationDuration={1200} />
              <Line dataKey="est" stroke="var(--azul)" strokeWidth={2.2} dot={false} animationDuration={1600} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </Cristal>

      <h2 className="subtitulo">Las 3 horas más baratas de cada día</h2>
      <div className="rejilla dias">
        {p.dias.map(d => (
          <Cristal key={d.date} className={`dia ${d.estimado ? 'est' : ''}`}>
            <div className="dia-cab"><span><b>{d.label}</b><small>{d.etiqueta}</small></span>
              <span className="dia-media"><Cuenta valor={d.media} dec={0} /><small>€/MWh media</small></span></div>
            <Sparkline valores={d.curva} color={d.estimado ? 'var(--azul)' : 'var(--tinta)'} alto={40} />
            <div className="chips-fila">{d.baratas.map(x => <span key={x} className={`chip ${d.estimado ? 'est' : ''}`}>{x}h</span>)}
              {d.franja_baratas && <small className="tenue">esas horas {num(d.franja_baratas[0], 0)}–{num(d.franja_baratas[1], 0)}</small>}</div>
          </Cristal>
        ))}
      </div>
      {valido(p.ancho_franja) && <p className="nota">En los días pronosticados (borde discontinuo) el orden es una estimación: la franja
        del {w.nominal} % mide de mediana {num(p.ancho_franja, 0)} €/MWh de ancho, así que horas con precios parecidos pueden cambiar de puesto.</p>}

      <MapaSemana w={w} />
    </>
  );
}

const NIVELES = ['barato', 'medio', 'caro'] as const;

function MapaSemana({w}: {w: Web}) {
  const [sel, setSel] = useState<string | null>(null);
  const {dias, celdas, t1, t2} = useMemo(() => {
    const filas = w.proximos.serie.filter(s => valido(s.v)).map(s => ({...s, ms: Date.parse(s.t)}));
    const vals = filas.map(f => f.v as number).sort((a, b) => a - b);
    const q = (p: number) => vals[Math.min(vals.length - 1, Math.floor(p * vals.length))];
    const porDia = new Map<string, typeof filas>();
    const fd = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit'});
    filas.forEach(f => { const k = fd.format(f.ms); porDia.set(k, [...(porDia.get(k) || []), f]); });
    const top = new Set<string>();
    porDia.forEach(fs => [...fs].sort((a, b) => (a.v as number) - (b.v as number)).slice(0, 3).forEach(f => top.add(f.t)));
    return {dias: [...porDia.keys()], celdas: porDia, t1: q(1 / 3), t2: q(2 / 3), top};
  }, [w.proximos.serie]);
  const top = useMemo(() => {
    const s = new Set<string>();
    celdas.forEach(fs => [...fs].sort((a, b) => (a.v as number) - (b.v as number)).slice(0, 3).forEach(f => s.add(f.t)));
    return s;
  }, [celdas]);
  const nivel = (v: number) => (v <= t1 ? 0 : v <= t2 ? 1 : 2);
  if (!dias.length) return null;
  const info = sel ? [...celdas.values()].flat().find(f => f.t === sel) : null;

  return (
    <Cristal className="mapa">
      <div className="tarjeta-cab"><h3>Mapa de la semana</h3>
        <div className="leyenda">{NIVELES.map(n => <span key={n}><i className={n} />{n[0].toUpperCase() + n.slice(1)}</span>)}
          <span><i className="punto" />3 más baratas del día</span></div></div>
      <p className="nota">Cada casilla es una hora. El color compara con toda la semana: un tercio barato, otro medio y otro caro.</p>
      <div className="mapa-rejilla" style={{gridTemplateColumns: `2.4rem repeat(${dias.length}, minmax(0, 1fr))`}} onMouseLeave={() => setSel(null)}>
        <span />
        {dias.map(d => <span key={d} className="mapa-col mono">{diaMadrid(celdas.get(d)![0].ms)}</span>)}
        {Array.from({length: 24}, (_, hora) => (
          <Fila key={hora} hora={hora} dias={dias} celdas={celdas} nivel={nivel} top={top} sel={sel} setSel={setSel} />
        ))}
      </div>
      <p className="mapa-info mono" aria-live="polite">{info ? `${diaMadrid(info.ms)} · ${horaMadrid(info.ms)}:00 · ${num(info.v, 1)} €/MWh · ${NIVELES[nivel(info.v as number)]} · ${info.tipo}` : 'Pasa el dedo o el ratón por una casilla'}</p>
    </Cristal>
  );
}

type Celda = {t: string; ms: number; v: number | null; tipo: string};
function Fila({hora, dias, celdas, nivel, top, sel, setSel}: {hora: number; dias: string[]; celdas: Map<string, Celda[]>;
  nivel: (v: number) => number; top: Set<string>; sel: string | null; setSel: (t: string | null) => void}) {
  return (
    <>
      <span className="mapa-hora mono">{hora % 4 === 0 ? `${String(hora).padStart(2, '0')}h` : ''}</span>
      {dias.map((d, j) => {
        const c = celdas.get(d)!.find(f => Number(horaMadrid(f.ms)) === hora);
        if (!c) return <span key={d} className="celda vacia" />;
        return (
          <motion.button key={d} type="button" className={`celda ${NIVELES[nivel(c.v as number)]} ${sel === c.t ? 'sel' : ''}`}
            aria-label={`${diaMadrid(c.ms)} ${hora}:00, ${num(c.v, 1)} €/MWh`}
            initial={{opacity: 0, scale: 0.6}} whileInView={{opacity: 1, scale: 1}} viewport={{once: true}}
            transition={{delay: (j * 24 + hora) * 0.0025, duration: 0.3}}
            onMouseEnter={() => setSel(c.t)} onFocus={() => setSel(c.t)} onClick={() => setSel(c.t)}>
            {top.has(c.t) && <i className="punto" />}
          </motion.button>
        );
      })}
    </>
  );
}
