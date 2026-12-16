import {motion} from 'motion/react';
import {Car} from 'lucide-react';
import {useState} from 'react';
import {Anillo, BarraH, Cabecera, Cristal, Cuenta, Kpi, Segmentos} from '../comp/ui';
import {T} from '../i18n';
import {eur, num, pct, valido, type Web} from '../lib/datos';

const A = T.ahorro;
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

  const tit = A.titular(pct(t?.captura));

  return (
    <>
      <Cabecera kicker={A.kicker} titulo={A.titulo}>
        {A.lead(o.periodo.inicio, o.periodo.fin)}
      </Cabecera>
      <Segmentos etiqueta={A.duracion} valor={k} onCambio={setK}
        opciones={Object.keys(o.titular).filter(x => o.titular[x]).map(x => ({v: x, t: A.seguidas(x)}))} />

      {t && (
        <div className="rejilla inicio">
          <Cristal acento className="heroe">
            <div className="heroe-txt">
              <span className="chip-claro">{A.bloque(k)}</span>
              <h2>{tit[0]}<em>{tit[1]}</em>{tit[2]}</h2>
              <p>{A.frente(num(t.ahorro, 1), num(t.ahorro_oraculo, 1))}
                {valido(menos) && A.mesa(num(menos * 100, 0))}</p>
            </div>
            <div className="heroe-anillo">
              <Anillo frac={t.captura} color="#fff"><b><Cuenta valor={t.captura * 100} dec={1} /><small>%</small></b><span>{A.captura}</span></Anillo>
            </div>
          </Cristal>
          <Cristal className="comparativa">
            <h3>{A.precioBloque}</h3>
            {[{n: A.mediaDia, v: t.media, c: 'var(--rojo)'}, {n: A.dePulso, v: t.elegido, c: 'var(--azul)'},
              {n: A.delOraculo, v: t.oraculo, c: 'var(--verde)'}].map((x, i) => (
              <motion.div key={x.n} className="comp-fila" initial={{opacity: 0, x: -10}} animate={{opacity: 1, x: 0}} transition={{delay: 0.2 + i * 0.1}}>
                <span>{x.n}</span><BarraH frac={x.v / t.media} color={x.c} /><b className="mono">{num(x.v, 1)}</b>
              </motion.div>
            ))}
            <p className="nota">{A.acierto(pct(t.acierto, 0), pct(t.solape_50, 0))}</p>
          </Cristal>
        </div>
      )}

      <div className="rejilla dos">
        <Cristal className="tabla-modelos">
          <h3>{A.porModelo}</h3>
          <ul>{filas.map(f => (
            <li key={f.id} className={f.id === o.modelo ? 'principal' : ''}>
              <span>{nombre(f.id)}</span>
              <BarraH frac={(f.r!.captura - minC) / (1 - minC)} color={f.id === o.modelo ? 'var(--azul)' : 'var(--tinta-2)'} />
              <b className="mono">{pct(f.r!.captura)}</b>
            </li>
          ))}</ul>
          <p className="nota">{A.eje(pct(minC, 0))}</p>
        </Cristal>
        <Cristal className="tabla-modelos">
          <h3>{A.porAntelacion}</h3>
          <ul>{Object.entries(o.por_horizonte[k] || {}).map(([h, c]) => (
            <li key={h}><span>D+{h}</span><BarraH frac={valido(c) ? (c - 0.85) / 0.15 : 0} color="var(--azul)" /><b className="mono">{pct(c)}</b></li>
          ))}</ul>
          <p className="nota">{A.lejos}</p>
        </Cristal>
      </div>

      {o.coche && (
        <div className="rejilla kpis">
          <Kpi icono={<Car size={16} />} etiqueta={A.coche} color="var(--verde)" chip={`${num(o.coche.kwh, 0)} kWh · ${o.coche.horas} h`}
            pie={<span className="tenue">{A.cocheOraculo(eur(o.coche.ahorro_oraculo_anual_eur, 0))}</span>}>
            {T.eurA}<Cuenta valor={o.coche.ahorro_anual_eur} dec={0} /> <small>{A.ahorrados}</small>
          </Kpi>
        </div>
      )}
      <p className="nota">{o.coche?.nota ?? A.nota}</p>
    </>
  );
}
