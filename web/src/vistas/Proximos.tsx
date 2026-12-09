import {motion} from 'motion/react';
import {Fragment, useMemo, useState} from 'react';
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
              <Area dataKey="banda" stroke="none" fill="var(--azul)" fillOpacity={0.18} animationDuration={1200} connectNulls={false} />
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
type Celda = {t: string; ms: number; v: number; tipo: string; hora: number; vez: number};

function MapaSemana({w}: {w: Web}) {
  const [sel, setSel] = useState<string | null>(null);
  const {dias, celdas, filas, top, t1, t2} = useMemo(() => {
    const fd = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit'});
    const porDia = new Map<string, Celda[]>();
    for (const s of w.proximos.serie) {
      if (!valido(s.v)) continue;
      const ms = Date.parse(s.t), k = fd.format(ms), hora = Number(horaMadrid(ms));
      const lista = porDia.get(k) || [];
      // la 02:00 repetida del cambio de hora de octubre es la segunda «vez» de esa hora
      lista.push({t: s.t, ms, v: s.v, tipo: s.tipo, hora, vez: lista.filter(c => c.hora === hora).length});
      porDia.set(k, lista);
    }
    const vals = [...porDia.values()].flat().map(c => c.v).sort((a, b) => a - b);
    const q = (p: number) => vals[Math.min(vals.length - 1, Math.floor(p * vals.length))];
    const top = new Set<string>();
    porDia.forEach(cs => [...cs].sort((a, b) => a.v - b.v).slice(0, 3).forEach(c => top.add(c.t)));
    const claves = new Set<string>();
    porDia.forEach(cs => cs.forEach(c => claves.add(`${c.hora}-${c.vez}`)));
    const filas = [...claves].map(k => k.split('-').map(Number)).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    return {dias: [...porDia.keys()], celdas: porDia, filas, top, t1: q(1 / 3), t2: q(2 / 3)};
  }, [w.proximos.serie]);
  const nivel = (v: number) => (v <= t1 ? 0 : v <= t2 ? 1 : 2);
  if (!dias.length) return null;
  const info = sel ? [...celdas.values()].flat().find(c => c.t === sel) : null;

  return (
    <Cristal className="mapa">
      <div className="tarjeta-cab"><h3>Mapa de la semana</h3>
        <div className="leyenda">{NIVELES.map(n => <span key={n}><i className={n} />{n[0].toUpperCase() + n.slice(1)}</span>)}
          <span><i className="punto" />3 más baratas del día</span></div></div>
      <p className="nota">Cada casilla es una hora. El color compara con toda la semana: un tercio barato, otro medio y otro caro.</p>
      <div className="mapa-rejilla" style={{gridTemplateColumns: `2.4rem repeat(${dias.length}, minmax(0, 1fr))`}} onMouseLeave={() => setSel(null)}>
        <span />
        {dias.map(d => <span key={d} className="mapa-col mono">{diaMadrid(celdas.get(d)![0].ms)}</span>)}
        {filas.map(([hora, vez], fi) => (
          <Fragment key={`${hora}-${vez}`}>
            <span className="mapa-hora mono">{vez ? `${String(hora).padStart(2, '0')}h²` : hora % 4 === 0 ? `${String(hora).padStart(2, '0')}h` : ''}</span>
            {dias.map((d, j) => {
              const c = celdas.get(d)!.find(x => x.hora === hora && x.vez === vez);
              if (!c) return <span key={d} className="celda vacia" />;
              const etq = `${diaMadrid(c.ms)} ${horaMadrid(c.ms)}:00${vez ? ' (2ª)' : ''}`;
              return (
                <motion.button key={d} type="button" className={`celda ${NIVELES[nivel(c.v)]} ${sel === c.t ? 'sel' : ''}`}
                  aria-label={`${etq}, ${num(c.v, 1)} €/MWh`}
                  initial={{opacity: 0, scale: 0.6}} whileInView={{opacity: 1, scale: 1}} viewport={{once: true}}
                  transition={{delay: (j * 24 + fi) * 0.0025, duration: 0.3}}
                  onMouseEnter={() => setSel(c.t)} onFocus={() => setSel(c.t)} onClick={() => setSel(c.t)}>
                  {top.has(c.t) && <i className="punto" />}
                </motion.button>
              );
            })}
          </Fragment>
        ))}
      </div>
      <p className="mapa-info mono" aria-live="polite">{info ? `${diaMadrid(info.ms)} · ${horaMadrid(info.ms)}:00${info.vez ? ' (2ª)' : ''} · ${num(info.v, 1)} €/MWh · ${NIVELES[nivel(info.v)]} · ${info.tipo}` : 'Pasa el dedo o el ratón por una casilla'}</p>
    </Cristal>
  );
}
