import {CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import {BarraH, Cabecera, Cristal, Cuenta} from '../comp/ui';
import {num, pct, type Web} from '../lib/datos';

const COLORES: Record<string, string> = {
  lgbm_meteo: 'var(--azul)', lgbm_direct: 'var(--verde)', lasso_ar: 'var(--ambar)',
  persistence_last_day: 'var(--rojo)', lag7_weekly: 'var(--tinta-2)',
};
const TRAZO: Record<string, string | undefined> = {persistence_last_day: '6 4', lag7_weekly: '2 4'};

export default function Precision({w}: {w: Web}) {
  const p = w.precision!;
  const hs = Object.keys(p.skill);
  const datos = hs.map(h => Object.fromEntries([['h', Number(h)], ...p.modelos.map(m => [m.id, m.mae[h]])]));
  const maxSkill = Math.max(...Object.values(p.skill));

  return (
    <>
      <Cabecera kicker="04 · Precisión" titulo="Cuánto se equivoca, según la antelación.">
        Error absoluto medio (MAE) del backtest {w.periodo ?? ''}, por días de antelación. Más bajo es mejor. La referencia
        honesta es repetir el último día publicado: es lo que haría cualquiera sin modelo.
      </Cabecera>
      <div className="rejilla dos">
        <Cristal className="tarjeta-graf ancha">
          <div className="tarjeta-cab"><h3>MAE por antelación (€/MWh)</h3></div>
          <div className="grafico" style={{height: 320}}>
            <ResponsiveContainer>
              <LineChart data={datos} margin={{top: 10, right: 12, bottom: 0, left: 0}}>
                <CartesianGrid stroke="var(--rejilla)" vertical={false} />
                <XAxis dataKey="h" tickFormatter={h => `D+${h}`} tickLine={false} axisLine={false} />
                <YAxis tickLine={false} axisLine={false} width={40} domain={['auto', 'auto']} />
                <Tooltip content={({active, payload, label}) => active && payload?.length ? (
                  <div className="tooltip"><b>D+{label}</b>{[...payload].sort((a, b) => (a.value as number) - (b.value as number)).map(x =>
                    <span key={x.dataKey as string} style={{color: x.color}}>{x.name} · {num(x.value as number, 1)}</span>)}</div>) : null} />
                <Legend iconType="plainline" wrapperStyle={{fontSize: 12}} />
                {p.modelos.map(m => (
                  <Line key={m.id} dataKey={m.id} name={m.nombre} stroke={COLORES[m.id]} strokeWidth={m.principal ? 3 : 1.8}
                    strokeDasharray={TRAZO[m.id]} dot={{r: m.principal ? 4 : 3, strokeWidth: 0, fill: COLORES[m.id]}} animationDuration={1300} />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Cristal>
        <Cristal className="tabla-modelos">
          <h3>Mejora sobre «repetir el último día»</h3>
          <ul>{hs.map(h => (
            <li key={h}><span>D+{h}</span><BarraH frac={p.skill[h] / maxSkill} color="var(--verde)" /><b className="mono">{pct(p.skill[h])}</b></li>
          ))}</ul>
          {w.hero && <p className="kpi-valor grande"><Cuenta valor={w.hero.skill * 100} dec={1} /> <small>% de media</small></p>}
        </Cristal>
      </div>
      {w.cobertura && <Cristal className="nota-cristal"><h3>Franja de incertidumbre</h3><p>{w.cobertura}</p></Cristal>}
      <div className="rejilla kpis">
        {p.modelos.map(m => (
          <Cristal key={m.id} className={`modelo ${m.principal ? 'principal' : ''}`}>
            <span className="modelo-punto" style={{background: COLORES[m.id]}} />
            <b>{m.nombre}</b><small>{m.descripcion}</small>
          </Cristal>
        ))}
      </div>
    </>
  );
}
