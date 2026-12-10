import {motion} from 'motion/react';
import {Car} from 'lucide-react';
import {useState} from 'react';
import {Anillo, BarraH, Cabecera, Cristal, Cuenta, Kpi, Segmentos} from '../comp/ui';
import {num, pct, valido, type Web} from '../lib/datos';


export default function Ahorro({w}: {w: Web}) {
  const o = w.oraculo!;
  const nombre = (id: string) => w.precision?.modelos.find(m => m.id === id)?.nombre ?? id;
  const [k, setK] = useState('3');
  const t = o.titular[k];
  const ref = o.modelos_d2.persistence_last_day?.[k];
  const filas = Object.entries(o.modelos_d2).map(([id, r]) => ({id, r: r[k]})).filter(x => x.r && valido(x.r.captura))
    .sort((a, b) => b.r!.captura - a.r!.captura);
  const minC = Math.min(...filas.map(f => f.r!.captura)) - 0.01;
  const menos = t && ref && ref.arrepentimiento > 0 ? 1 - t.arrepentimiento / ref.arrepentimiento : null;

  return (
    <>
      <Cabecera kicker="04 · Ahorro frente al oráculo" titulo="¿Cuánto del ahorro posible se lleva quien sigue a Pulso?">
        Cada día del backtest se elige el bloque de horas más barato según el pronóstico a 2 días y se compara con el que habría
        elegido un oráculo que ya conociera el precio real. {o.periodo.inicio} – {o.periodo.fin}.
      </Cabecera>
      <Segmentos etiqueta="Duración del bloque" valor={k} onCambio={setK}
        opciones={Object.keys(o.titular).filter(x => o.titular[x]).map(x => ({v: x, t: `${x} h seguidas`}))} />

      {t && (
        <div className="rejilla inicio">
          <Cristal acento className="heroe">
            <div className="heroe-txt">
              <span className="chip-claro">Bloque de {k} h · D+2</span>
              <h2>Captura el <em>{pct(t.captura)}</em> del ahorro que conseguiría alguien que adivinara el precio</h2>
              <p>Frente a la media del día, Pulso ahorra {num(t.ahorro, 1)} €/MWh; el oráculo, {num(t.ahorro_oraculo, 1)}.
                {valido(menos) && <> Deja sobre la mesa un {num(menos * 100, 0)} % menos que repetir el último día publicado.</>}</p>
            </div>
            <div className="heroe-anillo">
              <Anillo frac={t.captura} color="#fff"><b><Cuenta valor={t.captura * 100} dec={1} /><small>%</small></b><span>captura</span></Anillo>
            </div>
          </Cristal>
          <Cristal className="comparativa">
            <h3>Precio medio del bloque elegido</h3>
            {[{n: 'Media del día', v: t.media, c: 'var(--rojo)'}, {n: 'Bloque de Pulso', v: t.elegido, c: 'var(--azul)'},
              {n: 'Bloque del oráculo', v: t.oraculo, c: 'var(--verde)'}].map((x, i) => (
              <motion.div key={x.n} className="comp-fila" initial={{opacity: 0, x: -10}} animate={{opacity: 1, x: 0}} transition={{delay: 0.2 + i * 0.1}}>
                <span>{x.n}</span><BarraH frac={x.v / t.media} color={x.c} /><b className="mono">{num(x.v, 1)}</b>
              </motion.div>
            ))}
            <p className="nota">€/MWh, mercado mayorista. Acierta exactamente el bloque óptimo el {pct(t.acierto, 0)} de los días y comparte
              al menos la mitad de horas con él el {pct(t.solape_50, 0)}.</p>
          </Cristal>
        </div>
      )}

      <div className="rejilla dos">
        <Cristal className="tabla-modelos">
          <h3>Captura por modelo (D+2)</h3>
          <ul>{filas.map(f => (
            <li key={f.id} className={f.id === o.modelo ? 'principal' : ''}>
              <span>{nombre(f.id)}</span>
              <BarraH frac={(f.r!.captura - minC) / (1 - minC)} color={f.id === o.modelo ? 'var(--azul)' : 'var(--tinta-2)'} />
              <b className="mono">{pct(f.r!.captura)}</b>
            </li>
          ))}</ul>
          <p className="nota">Barras con el eje empezando en {pct(minC, 0)} para que se vean las diferencias.</p>
        </Cristal>
        <Cristal className="tabla-modelos">
          <h3>Captura según la antelación</h3>
          <ul>{Object.entries(o.por_horizonte[k] || {}).map(([h, c]) => (
            <li key={h}><span>D+{h}</span><BarraH frac={valido(c) ? (c - 0.85) / 0.15 : 0} color="var(--azul)" /><b className="mono">{pct(c)}</b></li>
          ))}</ul>
          <p className="nota">Cuanto más lejos el día, menos información; la captura apenas cae.</p>
        </Cristal>
      </div>

      {o.coche && (
        <div className="rejilla kpis">
          <Kpi icono={<Car size={16} />} etiqueta="Coche eléctrico al año" color="var(--verde)" chip={`${num(o.coche.kwh, 0)} kWh · ${o.coche.horas} h`}
            pie={<span className="tenue">el oráculo, {num(o.coche.ahorro_oraculo_anual_eur, 0)} €</span>}>
            <Cuenta valor={o.coche.ahorro_anual_eur} dec={0} /> <small>€ ahorrados</small>
          </Kpi>
        </div>
      )}
      <p className="nota">{(o.coche as {nota?: string} | null)?.nota ?? 'Solo precio mayorista (OMIE): sin peajes, cargos ni impuestos.'}</p>
    </>
  );
}
