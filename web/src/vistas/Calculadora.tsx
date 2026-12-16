import {AnimatePresence, motion} from 'motion/react';
import {Car, Droplets, Flame, Settings2, Shirt, UtensilsCrossed} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';
import {BarraH, Cabecera, Cristal, Cuenta, Segmentos} from '../comp/ui';
import {T} from '../i18n';
import {etiquetaDia, etiquetaHoras, eur, json, valido, type ResultadoCalc, type Web} from '../lib/datos';

const C = T.calc;

type Forecast = {days: {date: string; label: string; horizon: number; hours: {pvpc: number | null}[]}[]};
const ICONOS: Record<string, typeof Car> = {coche: Car, lavadora: Shirt, lavavajillas: UtensilsCrossed, bomba: Flame, personalizado: Settings2};

export default function Calculadora({w}: {w: Web}) {
  const api = window.PulsoAhorro;
  const [fc, setFc] = useState<Forecast | null>(null);
  const [error, setError] = useState(false);
  const [preset, setPreset] = useState('coche');
  const [kwh, setKwh] = useState(40);
  const [horas, setHoras] = useState(6);
  const [dia, setDia] = useState('todos');
  useEffect(() => { json<Forecast>('/data/forecast.json').then(setFc).catch(() => setError(true)); }, []);

  const elegir = (id: string) => {
    const p = api?.PRESETS.find(x => x.id === id);
    setPreset(id); if (p) { setKwh(p.kwh); setHoras(p.hours); }
  };
  const valido_ = valido(kwh) && kwh >= 0.1 && kwh <= 200 && Number.isInteger(horas) && horas >= 1 && horas <= 12;
  const res: ResultadoCalc[] = useMemo(() => (api && fc && valido_ ? api.calcular(fc.days, kwh, horas, dia === 'todos' ? null : [dia]) : []),
    [api, fc, kwh, horas, dia, valido_]);
  const mejor = res.length ? res.reduce((a, b) => (b.coste_mejor < a.coste_mejor ? b : a)) : null;
  const peor = Math.max(1e-9, ...res.map(r => r.coste_peor));
  const label = (d: string) => etiquetaDia(fc?.days.find(x => x.date === d)?.label ?? d);
  const rango = (r: ResultadoCalc) => etiquetaHoras(api!.rango_horas(r));

  return (
    <>
      <Cabecera kicker={C.kicker} titulo={C.titulo}>
        {C.lead}
      </Cabecera>
      <div className="rejilla calc">
        <Cristal className="calc-controles">
          <h3>{C.consumo}</h3>
          <div className="aparatos">
            {api?.PRESETS.map(p => {
              const I = ICONOS[p.id] ?? Droplets;
              return (
                <button key={p.id} type="button" aria-pressed={preset === p.id} onClick={() => elegir(p.id)} className="aparato">
                  <I size={18} /><span>{C.aparatos[p.id] ?? p.name}</span>
                </button>
              );
            })}
          </div>
          <div className="campos">
            <label>{C.energia}<input type="number" inputMode="decimal" min={0.1} max={200} step={0.1} value={kwh}
              onChange={e => { setKwh(Number(e.target.value)); setPreset('personalizado'); }} /></label>
            <label>{C.horas}<input type="number" inputMode="numeric" min={1} max={12} step={1} value={horas}
              onChange={e => { setHoras(Number(e.target.value)); setPreset('personalizado'); }} /></label>
          </div>
          {fc && <><h3>{C.dia}</h3><Segmentos etiqueta={C.dia} valor={dia} onCambio={setDia}
            opciones={[{v: 'todos', t: C.todos}, ...fc.days.map(d => ({v: d.date, t: etiquetaDia(d.label).split(' ').slice(0, 2).join(' ')}))]} /></>}
        </Cristal>

        <Cristal acento className="calc-mejor">
          {error && <p>{C.error}</p>}
          {!valido_ && <p>{C.invalido}</p>}
          {mejor && (
            <>
              <span className="chip-claro">{C.mejor} · {label(mejor.dia)}</span>
              <p className="calc-rango serif">{rango(mejor)}</p>
              <div className="calc-cifras">
                <div><small>{C.coste}</small><b>{T.eurA}<Cuenta valor={mejor.coste_mejor} dec={2} />{T.eurD}</b></div>
                <div><small>{C.ahorroMedia}</small><b>−{T.eurA}<Cuenta valor={mejor.ahorro_vs_medio} dec={2} />{T.eurD}</b></div>
                <div><small>{C.vsPeor}</small><b>−{T.eurA}<Cuenta valor={mejor.ahorro_vs_peor} dec={2} />{T.eurD}</b></div>
              </div>
              {valido(mejor.coste_mejor_p10) && valido(mejor.coste_mejor_p90) &&
                <p className="calc-franja">{C.franja} {eur(mejor.coste_mejor_p10)} – {eur(mejor.coste_mejor_p90)}</p>}
            </>
          )}
        </Cristal>
      </div>

      {res.length > 1 && (
        <Cristal className="calc-tabla">
          <div className="tarjeta-cab"><h3>{C.porDia}</h3>
            <div className="leyenda"><span><i className="verde" />{C.mejor}</span><span><i className="banda" />{C.peor}</span></div></div>
          <ul>
            <AnimatePresence initial={false}>
              {res.map(r => (
                <motion.li key={r.dia} layout initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}}>
                  <span className="ct-dia"><b>{label(r.dia)}</b><small>{r.pvpc ? C.pvpc : C.mayorista}</small></span>
                  <span className="ct-rango mono">{rango(r)}</span>
                  <span className="ct-barras"><BarraH frac={r.coste_mejor / peor} color="var(--verde)" /><BarraH frac={r.coste_peor / peor} color="var(--linea)" /></span>
                  <span className="ct-coste mono">{eur(r.coste_mejor)}<small>−{eur(r.ahorro_vs_medio)} {C.vsMedia}</small></span>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        </Cristal>
      )}
      {w.calculadora.sin_pvpc && res.some(r => !r.pvpc) && (
        <p className="aviso"><b>{C.sinPvpcT}</b>{C.sinPvpc}</p>
      )}
      <p className="nota">{C.formula(w.calculadora.con_pvpc)}{w.calculadora.precision}</p>
    </>
  );
}
