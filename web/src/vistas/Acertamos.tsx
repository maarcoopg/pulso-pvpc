import {AnimatePresence, motion} from 'motion/react';
import {Pause, Play} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';
import {Area, Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {BarraH, Cabecera, Cristal, Cuenta} from '../comp/ui';
import {IDIOMA, LOCALE, T} from '../i18n';
import {type Acertamos as Datos, cargarAcertamos, eurMwh, num, valido, type Web} from '../lib/datos';

const COLORES: Record<string, string> = {
  lgbm_meteo: 'var(--azul)', lgbm_direct: 'var(--verde)', persistence_last_day: 'var(--rojo)', lag7_weekly: 'var(--tinta-2)',
};

export default function Acertamos({w}: {w: Web}) {
  const [a, setA] = useState<Datos | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => { cargarAcertamos().then(setA).catch(() => setError(true)); }, []);

  return (
    <>
      <Cabecera kicker={T.acertamos.kicker} titulo={T.acertamos.titulo}>
        {T.acertamos.lead}
      </Cabecera>
      {error && <p className="aviso">{T.acertamos.error}</p>}
      {!a && !error && <div className="cargando"><span className="latido" />{T.acertamos.cargando}</div>}
      {a && <Contenido a={a} w={w} />}
    </>
  );
}

function Contenido({a, w}: {a: Datos; w: Web}) {
  const pulso = a.modelos.find(m => m.principal);
  const ref = a.modelos.find(m => m.id === 'persistence_last_day');
  const mejora = pulso && ref && valido(pulso.mae) && valido(ref.mae) && ref.mae > 0 ? 1 - pulso.mae / ref.mae : null;
  const maxMae = Math.max(...a.modelos.map(m => m.mae ?? 0));
  return (
    <>
      <div className="rejilla kpis">
        <Cristal className="kpi"><span className="kpi-etq">{T.acertamos.errorMedio}</span>
          <div className="kpi-valor"><Cuenta valor={pulso?.mae} dec={1} /><small> €/MWh</small></div>
          <p className="nota">{T.acertamos.comprobadas(a.n_horas)}</p></Cristal>
        <Cristal className="kpi"><span className="kpi-etq">{T.acertamos.frente}</span>
          <div className="kpi-valor">{valido(mejora) ? <><Cuenta valor={mejora * 100} dec={0} /><small>{T.acertamos.menosError}</small></> : '—'}</div>
          <p className="nota">{T.acertamos.sinModelo}</p></Cristal>
        <Cristal className="kpi"><span className="kpi-etq">{T.acertamos.dias}</span>
          <div className="kpi-valor"><Cuenta valor={a.n_dias} dec={0} /></div>
          <p className="nota">{T.acertamos.desde(fecha(a.desde))}</p></Cristal>
      </div>
      {a.n_dias < 30 && <p className="nota">{T.acertamos.pocosDias}</p>}

      <Explorador a={a} />

      <div className="rejilla dos">
        <Cristal className="tabla-modelos">
          <h3>{T.acertamos.porModelo}</h3>
          <ul>{a.modelos.map(m => (
            <li key={m.id} className={m.principal ? 'principal' : ''}><span>{m.nombre}</span>
              <BarraH frac={(m.mae ?? 0) / (maxMae || 1)} color={COLORES[m.id]} /><b className="mono">{num(m.mae, 1)}</b></li>
          ))}</ul>
          <p className="nota">{T.acertamos.mismasHoras}</p>
        </Cristal>
        <Cristal className="tarjeta-graf">
          <div className="tarjeta-cab"><h3>{T.acertamos.porAntelacion}</h3>
            <div className="leyenda"><span><i className="azul" />Pulso</span><span><i className="rojo" />{T.acertamos.repetir}</span></div></div>
          <div className="grafico" style={{height: 220}}>
            <ResponsiveContainer>
              <BarChart data={a.por_h} margin={{top: 6, right: 6, bottom: 0, left: 0}} barGap={2}>
                <CartesianGrid stroke="var(--rejilla)" vertical={false} />
                <XAxis dataKey="h" tickFormatter={h => `D+${h}`} tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} width={34} />
                <Tooltip cursor={{fill: 'rgba(255,255,255,.04)'}} content={({active, payload}) => {
                  if (!active || !payload?.length) return null;
                  const d = payload[0].payload as Datos['por_h'][number];
                  return <div className="tooltip"><b>D+{d.h} · {T.acertamos.horas(d.n)}</b>Pulso {num(d.mae, 1)}<small>{T.acertamos.repetirMin} {num(d.mae_ref, 1)}</small></div>;
                }} />
                <Bar dataKey="mae" fill="var(--azul)" radius={[4, 4, 0, 0]} animationDuration={1000} />
                <Bar dataKey="mae_ref" fill="var(--rojo)" fillOpacity={0.55} radius={[4, 4, 0, 0]} animationDuration={1200} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Cristal>
      </div>

      {a.banda && <Banda b={a.banda} franja={a.franja} nominal={w.nominal} />}
    </>
  );
}

const fecha = (iso: string) => new Date(iso + 'T12:00:00').toLocaleDateString(LOCALE, {day: 'numeric', month: 'long'});

function Explorador({a}: {a: Datos}) {
  const [diaSel, setDiaSel] = useState(a.dias[0].date);
  const dia = a.dias.find(d => d.date === diaSel) ?? a.dias[0];
  const [hSel, setHSel] = useState<number | null>(null);
  const [play, setPlay] = useState(false);
  const pron = dia.pron;
  const actual = pron.find(p => p.h === hSel) ?? pron[pron.length - 1];

  useEffect(() => { setHSel(null); setPlay(false); }, [diaSel]);
  useEffect(() => {
    if (!play) return;
    const i = pron.findIndex(p => p.h === actual?.h);
    if (i >= pron.length - 1) { setPlay(false); return; }
    const t = setTimeout(() => setHSel(pron[i + 1].h), 1300);
    return () => clearTimeout(t);
  }, [play, actual, pron]);
  const reproducir = () => { if (!play) setHSel(pron[0]?.h ?? null); setPlay(!play); };

  const datos = useMemo(() => dia.horas.map((hora, i) => {
    const fila: Record<string, unknown> = {hora, real: dia.real[i]};
    for (const p of pron) fila[`h${p.h}`] = p.yhat[i];
    if (actual) {
      const lo = actual.lo[i], hi = actual.hi[i];
      fila.banda = valido(lo) && valido(hi) ? [lo, hi] : null;
      fila.pron = actual.yhat[i];
    }
    return fila;
  }), [dia, pron, actual]);

  return (
    <Cristal className="tarjeta-graf acertamos">
      <div className="tarjeta-cab"><h3>{T.acertamos.eligeDia}</h3>
        <div className="leyenda"><span><i className="tinta" />{T.acertamos.precioReal}</span><span><i className="azul" />{T.acertamos.pronostico}</span>
          <span><i className="banda" />{T.acertamos.franjaPub}</span><span><i className="fantasma" />{T.acertamos.otras}</span></div></div>
      <div className="dias-sel" role="group" aria-label={T.acertamos.dia}>
        {a.dias.map(d => (
          <button key={d.date} type="button" aria-pressed={d.date === dia.date} onClick={() => setDiaSel(d.date)}>
            {d.date === dia.date && <motion.span layoutId="dia-sel" className="seg-fondo" transition={{type: 'spring', bounce: 0.2, duration: 0.45}} />}
            <span>{d.label}</span>
          </button>
        ))}
      </div>
      {!pron.length ? <p className="nota">{T.acertamos.sinPron}</p> : (
        <>
          <div className="antelacion" role="group" aria-label={T.acertamos.antelacion}>
            <button type="button" className="play" onClick={reproducir} aria-label={play ? T.acertamos.pausar : T.acertamos.reproducir}>
              {play ? <Pause size={15} /> : <Play size={15} />}</button>
            {pron.map(p => (
              <button key={p.h} type="button" aria-pressed={p.h === actual?.h} onClick={() => { setPlay(false); setHSel(p.h); }}>
                {p.h === actual?.h && <motion.span layoutId="h-sel" className="seg-fondo" transition={{type: 'spring', bounce: 0.2, duration: 0.45}} />}
                <b>D+{p.h}</b><small className="mono">{num(p.mae, 1)}</small>
              </button>
            ))}
          </div>
          <div className="grafico" style={{height: 300}}>
            <ResponsiveContainer>
              <ComposedChart data={datos} margin={{top: 10, right: 8, bottom: 0, left: 0}}>
                <CartesianGrid stroke="var(--rejilla)" vertical={false} />
                <XAxis dataKey="hora" tickLine={false} axisLine={false} interval={3} />
                <YAxis tickLine={false} axisLine={false} width={40} domain={['auto', 'auto']} />
                <Tooltip content={({active, payload}) => {
                  if (!active || !payload?.length) return null;
                  const d = payload[0].payload as Record<string, number | null | [number, number]>;
                  const b = d.banda as [number, number] | null;
                  return <div className="tooltip"><b>{String(d.hora)}</b>{T.acertamos.real} {eurMwh(d.real as number, 1)}
                    <span style={{color: 'var(--azul)'}}>D+{actual?.h} {num(d.pron as number, 1)}</span>
                    {b && <small>{T.acertamos.franja} {num(b[0], 0)}–{num(b[1], 0)}</small>}</div>;
                }} />
                <Area dataKey="banda" stroke="none" fill="var(--azul)" fillOpacity={0.16} isAnimationActive={false} />
                {pron.filter(p => p.h !== actual?.h).map(p => (
                  <Line key={p.h} dataKey={`h${p.h}`} stroke="var(--tinta-2)" strokeOpacity={0.28} strokeWidth={1.2} dot={false} isAnimationActive={false} />
                ))}
                <Line dataKey="pron" stroke="var(--azul)" strokeWidth={2.4} dot={false} animationDuration={500} />
                <Line dataKey="real" stroke="var(--tinta)" strokeWidth={2.4} dot={false} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <AnimatePresence mode="wait">
            {actual && (
              <motion.p key={`${dia.date}-${actual.h}`} className="mapa-info mono" initial={{opacity: 0, y: 4}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}}>
                {T.acertamos.emitido(actual.run_label, actual.h, num(actual.mae, 1))}
                {valido(actual.mae_ref) && <> · {T.acertamos.repetirInfo} {IDIOMA === 'en' ? eurMwh(actual.mae_ref, 1) : num(actual.mae_ref, 1)}</>}
                {valido(actual.dentro) && <> · {T.acertamos.dentroDe(num(actual.dentro, 0))}</>}
              </motion.p>
            )}
          </AnimatePresence>
        </>
      )}
    </Cristal>
  );
}

function Banda({b, franja, nominal}: {b: NonNullable<Datos['banda']>; franja: Datos['franja']; nominal: number}) {
  const hoy = b.hoy?.horizontes ?? {};
  const hs = Object.keys(hoy).map(Number).sort((x, y) => x - y);
  const maxM = Math.max(1, ...hs.map(h => hoy[String(h)].abajo + hoy[String(h)].arriba));
  const meses = b.por_mes.map(m => ({label: m.label, fija: m.fija.cobertura, adapt: m.adaptativa.cobertura}));
  return (
    <>
      <h2 className="subtitulo">{T.acertamos.ancha}</h2>
      <p className="nota">{T.acertamos.anchaNota(nominal)}</p>
      <div className="rejilla kpis">
        <Cristal className="kpi"><span className="kpi-etq">{T.acertamos.kpiPub}</span>
          <div className="kpi-valor"><Cuenta valor={franja.cobertura} dec={0} /><small>{T.acertamos.dentro}</small></div>
          <p className="nota">{T.acertamos.ancho(num(franja.ancho, 0))}</p></Cristal>
        <Cristal className="kpi"><span className="kpi-etq">{T.acertamos.kpiFija}</span>
          <div className="kpi-valor"><Cuenta valor={b.backtest.fija.cobertura} dec={1} /><small>{T.acertamos.dentro}</small></div>
          <p className="nota">{T.acertamos.ancho(num(b.backtest.fija.ancho, 0))}</p></Cristal>
        <Cristal className="kpi" acento><span className="kpi-etq">{T.acertamos.kpiAdapt}</span>
          <div className="kpi-valor"><Cuenta valor={b.backtest.adaptativa.cobertura} dec={1} /><small>{T.acertamos.dentro}</small></div>
          <p className="nota">{T.acertamos.ancho(num(b.backtest.adaptativa.ancho, 0))}{T.acertamos.objetivo(nominal)}</p></Cristal>
      </div>
      <Cristal className="nota-cristal">
        <h3>{T.acertamos.quePasa}</h3>
        <p>{T.acertamos.pasa1(num(b.backtest.fija.cobertura, 1), nominal)}</p>
        <p>{T.acertamos.pasa2(b.escala_dias, b.ventana_dias, num(b.backtest.adaptativa.cobertura, 1))}</p>
      </Cristal>
      <div className="rejilla dos">
        {hs.length > 0 && (
          <Cristal className="tabla-modelos">
            <h3>{T.acertamos.margenHoy}</h3>
            <ul>{hs.map(h => {
              const c = hoy[String(h)];
              return <li key={h}><span>D+{h}</span><BarraH frac={(c.abajo + c.arriba) / maxM} color="var(--verde)" />
                <b className="mono">±{num((c.abajo + c.arriba) / 2, 0)}</b></li>;
            })}</ul>
            <p className="nota">{T.acertamos.margenNota(num((franja.ancho ?? NaN) / 2, 0))}
              {b.hoy?.metodo === 'simulada' && T.acertamos.simulada}</p>
          </Cristal>
        )}
        <Cristal className="tarjeta-graf">
          <div className="tarjeta-cab"><h3>{T.acertamos.porMes}</h3>
            <div className="leyenda"><span><i className="rojo" />{T.acertamos.fija}</span><span><i className="verde" />{T.acertamos.adaptativa}</span></div></div>
          <div className="grafico" style={{height: 240}}>
            <ResponsiveContainer>
              <ComposedChart data={meses} margin={{top: 10, right: 8, bottom: 0, left: 0}}>
                <CartesianGrid stroke="var(--rejilla)" vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} interval="preserveStartEnd" tickFormatter={l => String(l).split(' ')[0]} />
                <YAxis tickLine={false} axisLine={false} width={34} domain={[40, 100]} />
                <ReferenceLine y={nominal} stroke="var(--tinta-2)" strokeDasharray="4 4" />
                <Tooltip content={({active, payload}) => active && payload?.length ? (
                  <div className="tooltip"><b>{String(payload[0].payload.label)}</b>{T.acertamos.tipFija(num(payload[0].payload.fija, 0))}
                    <small>{T.acertamos.tipAdapt(num(payload[0].payload.adapt, 0))}</small></div>) : null} />
                <Legend content={() => null} />
                <Line dataKey="fija" stroke="var(--rojo)" strokeWidth={1.8} dot={{r: 2.5, strokeWidth: 0, fill: 'var(--rojo)'}} />
                <Line dataKey="adapt" stroke="var(--verde)" strokeWidth={2.4} dot={{r: 3, strokeWidth: 0, fill: 'var(--verde)'}} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <p className="nota">{T.acertamos.linea(nominal)}</p>
        </Cristal>
      </div>
    </>
  );
}
