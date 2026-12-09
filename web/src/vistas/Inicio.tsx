import {motion} from 'motion/react';
import {ArrowRight, Car, Clock, Sun, TrendingDown, Zap} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';
import {Area, AreaChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {Anillo, Cabecera, Cristal, Cuenta, Kpi, Sparkline} from '../comp/ui';
import {num, saludo, valido, type DiaHoy, type Web} from '../lib/datos';

const COLOR = {barato: 'var(--verde)', medio: 'var(--ambar)', caro: 'var(--rojo)', '': 'var(--azul)'} as const;

function useAhora(cadaMs = 30000) {
  const [t, setT] = useState(Date.now());
  useEffect(() => {
    const i = setInterval(() => setT(Date.now()), cadaMs);
    const v = () => { if (!document.hidden) setT(Date.now()); };
    document.addEventListener('visibilitychange', v);
    return () => { clearInterval(i); document.removeEventListener('visibilitychange', v); };
  }, [cadaMs]);
  return t;
}

/** Estado del día a mostrar según la hora de Madrid (lógica de site/assets/hoy.js). */
function useHoy(w: Web) {
  const ahora = useAhora();
  return useMemo(() => {
    const api = window.PulsoHoy, days = w.hoy?.days;
    if (!api || !days?.length) return null;
    const sel = api.elegirDia(days, ahora);
    if (!sel) return null;
    const {dia, esHoy} = sel;
    const i = esHoy ? api.horaActual(dia, ahora) : -1;
    const vals = dia.hours.map(h => h.v).filter(valido);
    const t = api.terciles(vals);
    const media = vals.reduce((a, b) => a + b, 0) / vals.length;
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const actual = i >= 0 && valido(dia.hours[i].v) ? dia.hours[i].v! : media;
    return {dia, esHoy, i, t, media, lo, hi, actual, nivel: i >= 0 ? api.nivel(actual, t) : '' as const,
      tramos: api.tramosBaratos(dia), imin: dia.hours.findIndex(h => h.v === lo), imax: dia.hours.findIndex(h => h.v === hi)};
  }, [w, ahora]);
}

const hh = (d: DiaHoy, i: number) => (i >= d.hours.length ? '24' : d.hours[i].label.replace(':00', ''));
const fmtPrecio = (d: DiaHoy, v: number) => (d.pvpc ? num(v / 1000, 3) : num(v, 0));
const unidad = (d: DiaHoy) => (d.pvpc ? '€/kWh' : '€/MWh');

export default function Inicio({w, ir}: {w: Web; ir: (id: string) => void}) {
  const h = useHoy(w);
  const hoy = new Intl.DateTimeFormat('es-ES', {weekday: 'long', day: 'numeric', month: 'long', timeZone: 'Europe/Madrid'}).format(new Date());
  const manana = w.proximos.dias[0];
  const coche = w.oraculo?.coche;
  const captura = w.oraculo?.titular['3']?.captura;

  return (
    <>
      <Cabecera kicker={hoy} titulo={<>{saludo()}<span className="punto">.</span></>}>
        Así está hoy el precio de la luz y lo que viene en los próximos días.
      </Cabecera>

      <div className="rejilla inicio">
        {w.hero && (
          <Cristal acento className="heroe">
            <div className="heroe-txt">
              <span className="chip-claro"><Zap size={13} /> Pronóstico a 2–7 días</span>
              <h2>Un <em>{num(w.hero.skill * 100, 1)} %</em> menos error que repetir el último día publicado</h2>
              <p>LightGBM con previsión meteorológica, validado con un backtest de {w.hero.dias_test ?? 365} días
                sin información futura: {num(w.hero.mae, 1)} €/MWh de error medio frente a {num(w.hero.mae_ref, 1)}.</p>
              <div className="heroe-botones">
                <button type="button" className="boton claro" onClick={() => ir('proximos')}>Próximos días <ArrowRight size={15} /></button>
                <button type="button" className="boton fantasma" onClick={() => ir('calculadora')}>Calcular ahorro</button>
              </div>
            </div>
            {valido(captura) && (
              <div className="heroe-anillo">
                <Anillo frac={captura} color="#fff">
                  <b><Cuenta valor={captura * 100} dec={1} /><small>%</small></b>
                  <span>del ahorro posible</span>
                </Anillo>
              </div>
            )}
          </Cristal>
        )}

        {h && (
          <Cristal className="ahora">
            <div className="ahora-cab"><span className="kicker"><span className="latido" /> {h.esHoy ? 'En directo' : 'Último día'}</span>
              <span className="mono tenue">{h.dia.label}</span></div>
            <Anillo frac={h.hi > h.lo ? (h.actual - h.lo) / (h.hi - h.lo) : 0.5} color={COLOR[h.nivel]}>
              <span className="k">{h.i >= 0 ? `Ahora · ${hh(h.dia, h.i)}–${hh(h.dia, h.i + 1)} h` : 'Media del día'}</span>
              <b className="serif">{fmtPrecio(h.dia, h.actual)}</b>
              <span className="u">{unidad(h.dia)}</span>
              {h.nivel && <span className={`nivel ${h.nivel}`}>{{barato: 'Hora barata', medio: 'Hora normal', caro: 'Hora cara'}[h.nivel]}</span>}
            </Anillo>
            <p className="nota">{h.dia.source}{h.dia.pvpc ? ', sin impuestos' : ''}.</p>
          </Cristal>
        )}
      </div>

      {h && (
        <div className="rejilla kpis">
          <Kpi icono={<Clock size={16} />} etiqueta="Media de hoy" color="var(--azul)"
            pie={<Sparkline valores={h.dia.hours.map(x => x.v)} marca={h.i >= 0 ? h.i : undefined} />}>
            {fmtPrecio(h.dia, h.media)} <small>{unidad(h.dia)}</small>
          </Kpi>
          <Kpi icono={<TrendingDown size={16} />} etiqueta="Hora más barata" color="var(--verde)" chip={`${hh(h.dia, h.imin)}–${hh(h.dia, h.imin + 1)} h`}
            pie={<span className="tenue">más cara {hh(h.dia, h.imax)} h · {fmtPrecio(h.dia, h.hi)}</span>}>
            {fmtPrecio(h.dia, h.lo)} <small>{unidad(h.dia)}</small>
          </Kpi>
          {manana && (
            <Kpi icono={<Sun size={16} />} etiqueta={`Mayorista ${manana.label}`} color="var(--ambar)" chip={manana.estimado ? 'estimado' : 'publicado'}
              pie={<Sparkline valores={manana.curva} color="var(--ambar)" />}>
              <Cuenta valor={manana.media} dec={0} /> <small>€/MWh</small>
            </Kpi>
          )}
          {coche && (
            <Kpi icono={<Car size={16} />} etiqueta="Coche eléctrico" color="var(--verde)" chip="al año"
              pie={<span className="tenue">cargando {num(coche.kwh, 0)} kWh en las horas que marca Pulso</span>}>
              <Cuenta valor={coche.ahorro_anual_eur} dec={0} /> <small>€ de ahorro</small>
            </Kpi>
          )}
        </div>
      )}

      {h && <CurvaHoy h={h} />}

      <Cristal className="lista-dias">
        <div className="tarjeta-cab"><h3>Próximos días</h3>
          <button type="button" className="enlace" onClick={() => ir('proximos')}>Ver detalle <ArrowRight size={14} /></button></div>
        <ul>
          {w.proximos.dias.map((d, k) => (
            <motion.li key={d.date} initial={{opacity: 0, x: -8}} whileInView={{opacity: 1, x: 0}} viewport={{once: true}}
              transition={{delay: k * 0.05, duration: 0.4}}>
              <span className="ld-dia"><b>{d.label}</b><small>{d.etiqueta}</small></span>
              <span className="ld-spark"><Sparkline valores={d.curva} alto={32} color={d.estimado ? 'var(--azul)' : 'var(--tinta)'} /></span>
              <span className="ld-chips">{d.baratas.map(x => <span key={x} className={`chip ${d.estimado ? 'est' : ''}`}>{x}h</span>)}</span>
              <span className="ld-media mono">{num(d.media, 0)}<small> €/MWh</small></span>
            </motion.li>
          ))}
        </ul>
      </Cristal>
    </>
  );
}

function CurvaHoy({h}: {h: NonNullable<ReturnType<typeof useHoy>>}) {
  const datos = h.dia.hours.map((x, k) => ({k, label: x.label, v: valido(x.v) ? (h.dia.pvpc ? x.v / 1000 : x.v) : null}));
  const f = (v: number) => (h.dia.pvpc ? num(v, 3) : num(v, 0));
  return (
    <Cristal className="curva-hoy">
      <div className="tarjeta-cab"><h3>{h.esHoy ? 'Hoy, ' : ''}{h.dia.label}</h3>
        <div className="leyenda"><span><i className="verde" />Horas baratas</span><span><i className="rojo" />Ahora</span></div></div>
      <div className="grafico" style={{height: 230}}>
        <ResponsiveContainer>
          <AreaChart data={datos} margin={{top: 10, right: 8, bottom: 0, left: 0}}>
            <defs><linearGradient id="g-hoy" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="var(--azul)" stopOpacity={0.45} /><stop offset="1" stopColor="var(--azul)" stopOpacity={0} />
            </linearGradient></defs>
            {h.tramos.map(r => <ReferenceArea key={r.ini} x1={r.ini} x2={r.fin} fill="var(--verde)" fillOpacity={0.14} stroke="none" />)}
            <XAxis dataKey="k" type="number" domain={[0, datos.length - 1]} ticks={datos.filter(d => /^(00|06|12|18):00$/.test(d.label)).map(d => d.k)}
              tickFormatter={k => datos[k]?.label.slice(0, 2) ?? ''} tickLine={false} axisLine={false} />
            <YAxis tickLine={false} axisLine={false} width={50} tickFormatter={f} domain={['auto', 'auto']} />
            <Tooltip cursor={{stroke: 'var(--tinta-2)', strokeDasharray: '3 3'}} content={({active, payload}) =>
              active && payload?.length ? <div className="tooltip"><b>{datos[payload[0].payload.k].label}</b>{f(payload[0].value as number)} {unidad(h.dia)}</div> : null} />
            <Area type="monotone" dataKey="v" stroke="var(--azul)" strokeWidth={2.5} fill="url(#g-hoy)" animationDuration={1400} />
            {h.i >= 0 && <ReferenceLine x={h.i} stroke="var(--rojo)" strokeDasharray="4 4" />}
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <div className="chips-fila">
        <span className="kicker">Horas baratas</span>
        {h.tramos.map(r => (
          <span key={r.ini} className="chip">{hh(h.dia, r.ini)}–{hh(h.dia, r.fin + 1)} h · {fmtPrecio(h.dia, r.media)}</span>
        ))}
      </div>
    </Cristal>
  );
}
