import {AnimatePresence, motion} from 'motion/react';
import {Car, Droplets, Flame, Settings2, Shirt, UtensilsCrossed} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';
import {BarraH, Cabecera, Cristal, Cuenta, Segmentos} from '../comp/ui';
import {json, num, valido, type ResultadoCalc, type Web} from '../lib/datos';

type Forecast = {days: {date: string; label: string; horizon: number; hours: {pvpc: number | null}[]}[]};
const ICONOS: Record<string, typeof Car> = {coche: Car, lavadora: Shirt, lavavajillas: UtensilsCrossed, bomba: Flame, personalizado: Settings2};
const eur = (x: number) => num(x, 2) + ' €';

export default function Calculadora({w}: {w: Web}) {
  const api = window.PulsoAhorro;
  const [fc, setFc] = useState<Forecast | null>(null);
  const [error, setError] = useState(false);
  const [preset, setPreset] = useState('coche');
  const [kwh, setKwh] = useState(40);
  const [horas, setHoras] = useState(6);
  const [dia, setDia] = useState('todos');
  useEffect(() => { json<Forecast>('./data/forecast.json').then(setFc).catch(() => setError(true)); }, []);

  const elegir = (id: string) => {
    const p = api?.PRESETS.find(x => x.id === id);
    setPreset(id); if (p) { setKwh(p.kwh); setHoras(p.hours); }
  };
  const valido_ = valido(kwh) && kwh >= 0.1 && kwh <= 200 && Number.isInteger(horas) && horas >= 1 && horas <= 12;
  const res: ResultadoCalc[] = useMemo(() => (api && fc && valido_ ? api.calcular(fc.days, kwh, horas, dia === 'todos' ? null : [dia]) : []),
    [api, fc, kwh, horas, dia, valido_]);
  const mejor = res.length ? res.reduce((a, b) => (b.coste_mejor < a.coste_mejor ? b : a)) : null;
  const peor = Math.max(1e-9, ...res.map(r => r.coste_peor));
  const label = (d: string) => fc?.days.find(x => x.date === d)?.label ?? d;

  return (
    <>
      <Cabecera kicker="03 · Calculadora de ahorro" titulo="Cuándo poner un consumo grande y cuánto se ahorra.">
        Elige un aparato, cuántas horas seguidas necesita y el día. Se busca el bloque de horas más barato
        y se compara con el precio medio del día y con el peor bloque.
      </Cabecera>
      <div className="rejilla calc">
        <Cristal className="calc-controles">
          <h3>Consumo</h3>
          <div className="aparatos">
            {api?.PRESETS.map(p => {
              const I = ICONOS[p.id] ?? Droplets;
              return (
                <button key={p.id} type="button" aria-pressed={preset === p.id} onClick={() => elegir(p.id)} className="aparato">
                  <I size={18} /><span>{p.name}</span>
                </button>
              );
            })}
          </div>
          <div className="campos">
            <label>Energía (kWh)<input type="number" inputMode="decimal" min={0.1} max={200} step={0.1} value={kwh}
              onChange={e => { setKwh(Number(e.target.value)); setPreset('personalizado'); }} /></label>
            <label>Horas seguidas<input type="number" inputMode="numeric" min={1} max={12} step={1} value={horas}
              onChange={e => { setHoras(Number(e.target.value)); setPreset('personalizado'); }} /></label>
          </div>
          {fc && <><h3>Día</h3><Segmentos etiqueta="Día" valor={dia} onCambio={setDia}
            opciones={[{v: 'todos', t: 'Todos'}, ...fc.days.map(d => ({v: d.date, t: d.label.split(' ').slice(0, 2).join(' ')}))]} /></>}
        </Cristal>

        <Cristal acento className="calc-mejor">
          {error && <p>No se han podido cargar los precios.</p>}
          {!valido_ && <p>Introduce entre 0,1 y 200 kWh y entre 1 y 12 horas seguidas.</p>}
          {mejor && (
            <>
              <span className="chip-claro">Mejor bloque · {label(mejor.dia)}</span>
              <p className="calc-rango serif">{api!.rango_horas(mejor)}</p>
              <div className="calc-cifras">
                <div><small>Coste</small><b><Cuenta valor={mejor.coste_mejor} dec={2} /> €</b></div>
                <div><small>Ahorro vs. media</small><b>−<Cuenta valor={mejor.ahorro_vs_medio} dec={2} /> €</b></div>
                <div><small>vs. peor bloque</small><b>−<Cuenta valor={mejor.ahorro_vs_peor} dec={2} /> €</b></div>
              </div>
              {valido(mejor.coste_mejor_p10) && valido(mejor.coste_mejor_p90) &&
                <p className="calc-franja">Franja orientativa {eur(mejor.coste_mejor_p10)} – {eur(mejor.coste_mejor_p90)}</p>}
            </>
          )}
        </Cristal>
      </div>

      {res.length > 1 && (
        <Cristal className="calc-tabla">
          <div className="tarjeta-cab"><h3>Comparación por día</h3>
            <div className="leyenda"><span><i className="verde" />Mejor bloque</span><span><i className="banda" />Peor bloque</span></div></div>
          <ul>
            <AnimatePresence initial={false}>
              {res.map(r => (
                <motion.li key={r.dia} layout initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}}>
                  <span className="ct-dia"><b>{label(r.dia)}</b><small>{r.pvpc ? 'PVPC estimado' : 'mayorista'}</small></span>
                  <span className="ct-rango mono">{api!.rango_horas(r)}</span>
                  <span className="ct-barras"><BarraH frac={r.coste_mejor / peor} color="var(--verde)" /><BarraH frac={r.coste_peor / peor} color="var(--linea)" /></span>
                  <span className="ct-coste mono">{eur(r.coste_mejor)}<small>−{eur(r.ahorro_vs_medio)} vs media</small></span>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        </Cristal>
      )}
      {w.calculadora.sin_pvpc && res.some(r => !r.pvpc) && (
        <p className="aviso"><b>Sin PVPC estimado en algunos días.</b> En los días marcados como «mayorista» los bloques se ordenan por el
          precio de OMIE, sin peajes, cargos ni impuestos; para el consumidor el bloque más barato puede ser otro.</p>
      )}
      <p className="nota">Coste = kWh × precio medio del bloque (€/MWh) / 1000{w.calculadora.con_pvpc ? ', con impuesto eléctrico (5,11 %) e IVA (21 %); solo el término de energía' : ', sin impuestos'}.
        El bloque se busca dentro del día elegido, sin pasar a la madrugada siguiente; los días de cambio de hora cuentan sus 23 o 25 horas reales. {w.calculadora.precision}</p>
    </>
  );
}
