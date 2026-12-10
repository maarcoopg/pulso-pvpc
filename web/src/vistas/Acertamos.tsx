import {AnimatePresence, motion} from 'motion/react';
import {Pause, Play} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';
import {Area, Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {BarraH, Cabecera, Cristal, Cuenta} from '../comp/ui';
import {type Acertamos as Datos, json, num, valido, type Web} from '../lib/datos';

const COLORES: Record<string, string> = {
  lgbm_meteo: 'var(--azul)', lgbm_direct: 'var(--verde)', persistence_last_day: 'var(--rojo)', lag7_weekly: 'var(--tinta-2)',
};

export default function Acertamos({w}: {w: Web}) {
  const [a, setA] = useState<Datos | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => { json<Datos>('./data/acertamos.json').then(setA).catch(() => setError(true)); }, []);

  return (
    <>
      <Cabecera kicker="02 · ¿Acertamos?" titulo="Lo que dijimos y lo que pasó.">
        Cada día Pulso publica su pronóstico y lo guarda. Cuando llega el precio real, aquí se compara: elige un día y mira cómo
        se fue prediciendo desde una semana antes (D+7) hasta dos días antes (D+2).
      </Cabecera>
      {error && <p className="aviso">No se han podido cargar las comparaciones.</p>}
      {!a && !error && <div className="cargando"><span className="latido" />Cargando…</div>}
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
        <Cristal className="kpi"><span className="kpi-etq">Error medio de Pulso</span>
          <div className="kpi-valor"><Cuenta valor={pulso?.mae} dec={1} /><small> €/MWh</small></div>
          <p className="nota">en {a.n_horas} horas ya comprobadas</p></Cristal>
        <Cristal className="kpi"><span className="kpi-etq">Frente a repetir el último día</span>
          <div className="kpi-valor">{valido(mejora) ? <><Cuenta valor={mejora * 100} dec={0} /><small> % menos error</small></> : '—'}</div>
          <p className="nota">la referencia sin modelo</p></Cristal>
        <Cristal className="kpi"><span className="kpi-etq">Días comprobados</span>
          <div className="kpi-valor"><Cuenta valor={a.n_dias} dec={0} /></div>
          <p className="nota">desde el {fecha(a.desde)}</p></Cristal>
      </div>
      {a.n_dias < 30 && <p className="nota">Aún son pocos días: estos números se moverán bastante hasta tener un mes o dos de pronósticos reales.
        La prueba larga (365 días) está en Precisión y Backtest.</p>}

      <Explorador a={a} />

      <div className="rejilla dos">
        <Cristal className="tabla-modelos">
          <h3>Error medio por modelo (€/MWh)</h3>
          <ul>{a.modelos.map(m => (
            <li key={m.id} className={m.principal ? 'principal' : ''}><span>{m.nombre}</span>
              <BarraH frac={(m.mae ?? 0) / (maxMae || 1)} color={COLORES[m.id]} /><b className="mono">{num(m.mae, 1)}</b></li>
          ))}</ul>
          <p className="nota">Mismas horas para todos: las que Pulso pronosticó y ya tienen precio real.</p>
        </Cristal>
        <Cristal className="tarjeta-graf">
          <div className="tarjeta-cab"><h3>Error según la antelación</h3>
            <div className="leyenda"><span><i className="azul" />Pulso</span><span><i className="rojo" />Repetir el último día</span></div></div>
          <div className="grafico" style={{height: 220}}>
            <ResponsiveContainer>
              <BarChart data={a.por_h} margin={{top: 6, right: 6, bottom: 0, left: 0}} barGap={2}>
                <CartesianGrid stroke="var(--rejilla)" vertical={false} />
                <XAxis dataKey="h" tickFormatter={h => `D+${h}`} tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} width={34} />
                <Tooltip cursor={{fill: 'rgba(255,255,255,.04)'}} content={({active, payload}) => {
                  if (!active || !payload?.length) return null;
                  const d = payload[0].payload as Datos['por_h'][number];
                  return <div className="tooltip"><b>D+{d.h} · {d.n} horas</b>Pulso {num(d.mae, 1)}<small>repetir último día {num(d.mae_ref, 1)}</small></div>;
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

const fecha = (iso: string) => new Date(iso + 'T12:00:00').toLocaleDateString('es-ES', {day: 'numeric', month: 'long'});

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
      <div className="tarjeta-cab"><h3>Elige un día</h3>
        <div className="leyenda"><span><i className="tinta" />Precio real</span><span><i className="azul" />Pronóstico</span>
          <span><i className="banda" />Franja publicada</span><span><i className="fantasma" />Otras antelaciones</span></div></div>
      <div className="dias-sel" role="group" aria-label="Día">
        {a.dias.map(d => (
          <button key={d.date} type="button" aria-pressed={d.date === dia.date} onClick={() => setDiaSel(d.date)}>
            {d.date === dia.date && <motion.span layoutId="dia-sel" className="seg-fondo" transition={{type: 'spring', bounce: 0.2, duration: 0.45}} />}
            <span>{d.label}</span>
          </button>
        ))}
      </div>
      {!pron.length ? <p className="nota">Para este día no hay pronósticos publicados.</p> : (
        <>
          <div className="antelacion" role="group" aria-label="Antelación del pronóstico">
            <button type="button" className="play" onClick={reproducir} aria-label={play ? 'Pausar' : 'Ver cómo cambió de D+7 a D+2'}>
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
                  return <div className="tooltip"><b>{String(d.hora)}</b>real {num(d.real as number, 1)} €/MWh
                    <span style={{color: 'var(--azul)'}}>D+{actual?.h} {num(d.pron as number, 1)}</span>
                    {b && <small>franja {num(b[0], 0)}–{num(b[1], 0)}</small>}</div>;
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
                Pronóstico emitido el {actual.run_label} (D+{actual.h}): error medio {num(actual.mae, 1)} €/MWh
                {valido(actual.mae_ref) && <> · repetir el último día {num(actual.mae_ref, 1)}</>}
                {valido(actual.dentro) && <> · {num(actual.dentro, 0)} % de las horas dentro de la franja</>}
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
      <h2 className="subtitulo">¿La franja es demasiado ancha?</h2>
      <p className="nota">La franja marca dónde debería caer el precio {nominal} de cada 100 horas. Si acierta siempre, no es que el modelo sea
        perfecto: es que la franja es más ancha de lo necesario y dice poco.</p>
      <div className="rejilla kpis">
        <Cristal className="kpi"><span className="kpi-etq">Franja publicada · días reales</span>
          <div className="kpi-valor"><Cuenta valor={franja.cobertura} dec={0} /><small> % dentro</small></div>
          <p className="nota">ancho medio {num(franja.ancho, 0)} €/MWh</p></Cristal>
        <Cristal className="kpi"><span className="kpi-etq">Franja fija · backtest 1 año</span>
          <div className="kpi-valor"><Cuenta valor={b.backtest.fija.cobertura} dec={1} /><small> % dentro</small></div>
          <p className="nota">ancho medio {num(b.backtest.fija.ancho, 0)} €/MWh</p></Cristal>
        <Cristal className="kpi" acento><span className="kpi-etq">Banda adaptativa · backtest</span>
          <div className="kpi-valor"><Cuenta valor={b.backtest.adaptativa.cobertura} dec={1} /><small> % dentro</small></div>
          <p className="nota">ancho medio {num(b.backtest.adaptativa.ancho, 0)} €/MWh · objetivo {nominal} %</p></Cristal>
      </div>
      <Cristal className="nota-cristal">
        <h3>Qué está pasando</h3>
        <p>En un año entero la franja fija no peca de ancha, sino de estrecha: contuvo el precio el {num(b.backtest.fija.cobertura, 1)} % de las
          horas, por debajo del {nominal} %. El problema es que se calibra con los últimos 56 días y aplica el mismo margen a todo. Octubre y
          noviembre fueron muy volátiles, así que en diciembre, con precios estables y errores pequeños, la franja se quedó enorme.</p>
        <p>La banda adaptativa escala el margen con el error de Pulso en los últimos {b.escala_dias} días ya comprobados (y su forma, con
          {' '}{b.ventana_dias} días de historia): se estrecha cuando el modelo acierta y se ensancha cuando el mercado se agita. En el backtest
          contiene el precio el {num(b.backtest.adaptativa.cobertura, 1)} % de las veces, mucho más cerca del objetivo.</p>
      </Cristal>
      <div className="rejilla dos">
        {hs.length > 0 && (
          <Cristal className="tabla-modelos">
            <h3>Margen de la banda adaptativa hoy</h3>
            <ul>{hs.map(h => {
              const c = hoy[String(h)];
              return <li key={h}><span>D+{h}</span><BarraH frac={(c.abajo + c.arriba) / maxM} color="var(--verde)" />
                <b className="mono">±{num((c.abajo + c.arriba) / 2, 0)}</b></li>;
            })}</ul>
            <p className="nota">€/MWh alrededor del pronóstico, frente a ±{num((franja.ancho ?? NaN) / 2, 0)} de media con la franja publicada estos días.
              {b.hoy?.metodo === 'simulada' && ' El pronóstico de hoy aún salió con la franja fija; la adaptativa se publica desde la próxima ejecución.'}</p>
          </Cristal>
        )}
        <Cristal className="tarjeta-graf">
          <div className="tarjeta-cab"><h3>% de horas dentro, mes a mes (backtest)</h3>
            <div className="leyenda"><span><i className="rojo" />Fija</span><span><i className="verde" />Adaptativa</span></div></div>
          <div className="grafico" style={{height: 240}}>
            <ResponsiveContainer>
              <ComposedChart data={meses} margin={{top: 10, right: 8, bottom: 0, left: 0}}>
                <CartesianGrid stroke="var(--rejilla)" vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} interval="preserveStartEnd" tickFormatter={l => String(l).split(' ')[0]} />
                <YAxis tickLine={false} axisLine={false} width={34} domain={[40, 100]} />
                <ReferenceLine y={nominal} stroke="var(--tinta-2)" strokeDasharray="4 4" />
                <Tooltip content={({active, payload}) => active && payload?.length ? (
                  <div className="tooltip"><b>{String(payload[0].payload.label)}</b>fija {num(payload[0].payload.fija, 0)} %
                    <small>adaptativa {num(payload[0].payload.adapt, 0)} %</small></div>) : null} />
                <Legend content={() => null} />
                <Line dataKey="fija" stroke="var(--rojo)" strokeWidth={1.8} dot={{r: 2.5, strokeWidth: 0, fill: 'var(--rojo)'}} />
                <Line dataKey="adapt" stroke="var(--verde)" strokeWidth={2.4} dot={{r: 3, strokeWidth: 0, fill: 'var(--verde)'}} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <p className="nota">La línea discontinua es el objetivo del {nominal} %.</p>
        </Cristal>
      </div>
    </>
  );
}
