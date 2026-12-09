import {useEffect, useMemo, useState} from 'react';
import {Area, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {Cabecera, Cristal, Cuenta, Kpi, Segmentos} from '../comp/ui';
import {diaMadrid, horaMadrid, json, num, type Web} from '../lib/datos';
import {Gauge, Shield, ShieldCheck} from 'lucide-react';

type Serie = {t0: number; dt?: number[]; y: (number | null)[]; yhat: (number | null)[]; p10: (number | null)[]; p90: (number | null)[]};

export default function Backtest({w}: {w: Web}) {
  const b = w.backtest!;
  const [h, setH] = useState(b.h0);
  const [m, setM] = useState(b.m0);
  const [serie, setSerie] = useState<{clave: string; s: Serie} | null>(null);
  const clave = `h${h}-${m}`;
  const [error, setError] = useState(false);
  useEffect(() => {
    let vivo = true; setError(false);
    json<Serie>(`./data/backtest/${clave}.json`).then(s => vivo && setSerie({clave, s})).catch(() => vivo && setError(true));
    return () => { vivo = false; };
  }, [clave]);
  // solo se pinta la serie de la selección actual (no la anterior mientras carga la nueva)
  const actual = serie?.clave === clave ? serie.s : null;
  const datos = useMemo(() => actual ? actual.y.map((y, i) => ({
    ms: actual.t0 + (actual.dt ? actual.dt[i] : i) * 3600000, y, yhat: actual.yhat[i],
    banda: actual.p10[i] !== null && actual.p90[i] !== null ? [actual.p10[i], actual.p90[i]] : null,
  })) : [], [actual]);
  // marcas a medianoche (Madrid), como mucho unas 8
  const lunes = datos.filter(d => horaMadrid(d.ms) === '00')
    .filter((_, i, a) => a.length < 10 || i % Math.ceil(a.length / 8) === 0).map(d => d.ms);
  const st = b.stats[String(h)] as Record<string, {cov: number; mae: number}> & {cov_h: number};
  const im = b.meses.findIndex(x => x.id === m);

  return (
    <>
      <Cabecera kicker="05 · Explorador del backtest" titulo="Pronóstico frente a lo que pasó, mes a mes.">
        Cada punto azul se calculó con los datos disponibles a las {w.corte} de {h} día{h > 1 ? 's' : ''} antes, sin mirar el futuro.
        La línea clara es el precio real.
      </Cabecera>
      <div className="controles">
        <Segmentos etiqueta="Antelación" valor={h} onCambio={setH} opciones={b.horizontes.map(x => ({v: x, t: `D+${x}`}))} />
        <label className="rango">
          <span className="mono">{b.meses[im]?.label}</span>
          <input type="range" min={0} max={b.meses.length - 1} value={im} onChange={e => setM(b.meses[Number(e.target.value)].id)} aria-label="Mes" />
        </label>
      </div>
      <div className="rejilla kpis">
        <Kpi icono={<Gauge size={16} />} etiqueta={`Error medio · ${b.meses[im]?.label}`} color="var(--azul)"><Cuenta valor={st[m]?.mae} dec={1} /> <small>€/MWh</small></Kpi>
        <Kpi icono={<Shield size={16} />} etiqueta="Dentro de la franja (mes)" color="var(--verde)"><Cuenta valor={st[m]?.cov} dec={0} /> <small>%</small></Kpi>
        <Kpi icono={<ShieldCheck size={16} />} etiqueta={`Dentro de la franja (año, D+${h})`} color="var(--ambar)"
          pie={<span className="tenue">objetivo {w.nominal} %</span>}><Cuenta valor={st.cov_h} dec={0} /> <small>%</small></Kpi>
      </div>
      <Cristal className="tarjeta-graf">
        <div className="tarjeta-cab"><h3>{b.meses[im]?.label} · D+{h}</h3>
          <div className="leyenda"><span><i className="tinta" />Real</span><span><i className="azul" />Pronóstico</span><span><i className="banda" />Franja</span></div></div>
        <div className="grafico" style={{height: 340}}>
          {error ? <p className="nota">No se ha podido cargar este mes.</p> : (
            <ResponsiveContainer>
              <ComposedChart data={datos} margin={{top: 10, right: 8, bottom: 0, left: 0}}>
                <XAxis dataKey="ms" type="number" scale="time" domain={['dataMin', 'dataMax']} ticks={lunes} tickFormatter={diaMadrid} tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} width={44} />
                <Tooltip content={({active, payload}) => {
                  if (!active || !payload?.length) return null;
                  const d = payload[0].payload as (typeof datos)[number];
                  return <div className="tooltip"><b>{diaMadrid(d.ms)} · {horaMadrid(d.ms)}:00</b><span>real {num(d.y, 1)}</span><span>pronóstico {num(d.yhat, 1)}</span></div>;
                }} />
                <Area dataKey="banda" stroke="none" fill="var(--azul)" fillOpacity={0.16} animationDuration={900} />
                <Line dataKey="y" stroke="var(--tinta)" strokeWidth={1.4} dot={false} animationDuration={900} />
                <Line dataKey="yhat" stroke="var(--azul)" strokeWidth={1.8} dot={false} animationDuration={1200} />
              </ComposedChart>
            </ResponsiveContainer>
          )}
        </div>
      </Cristal>
    </>
  );
}
