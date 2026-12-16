import {CloudSun, Database, FlaskConical, Receipt} from 'lucide-react';
import {Cabecera, Cristal} from '../comp/ui';
import {LOCALE, T} from '../i18n';
import type {Web} from '../lib/datos';

const M = T.metodo;

export default function Metodo({w}: {w: Web}) {
  const puntos = [
    {I: FlaskConical, t: M.walkT, d: M.walk(w.periodo ? w.periodo[0].toUpperCase() + w.periodo.slice(1) : M.durante, w.corte)},
    {I: Database, t: M.prediceT, d: M.predice},
    {I: CloudSun, t: M.meteoT, d: M.meteo},
    {I: Receipt, t: M.facturaT, d: M.factura},
  ];
  return (
    <>
      <Cabecera kicker={M.kicker} titulo={M.titulo} />
      <div className="rejilla dos">
        {puntos.map(p => (
          <Cristal key={p.t} className="metodo"><span className="kpi-icono"><p.I size={18} /></span><h3>{p.t}</h3><p>{p.d}</p></Cristal>
        ))}
      </div>
      <Cristal className="fuentes">
        <h3>{M.fuentes}</h3>
        <ul>
          <li>{M.omie[0]}<a href="https://www.omie.es" target="_blank" rel="noopener">{M.omie[1]}</a>{M.omie[2]}</li>
          <li>{M.openmeteo[0]}<a href="https://open-meteo.com" target="_blank" rel="noopener">{M.openmeteo[1]}</a>{M.openmeteo[2]}</li>
          <li>{M.ree[0]}<a href="https://www.ree.es/es/datos/apidatos" target="_blank" rel="noopener">{M.ree[1]}</a>{M.ree[2]}</li>
          <li>{M.titulares}</li>
        </ul>
        <p className="nota mono">{M.codigo}<a href="https://github.com/maarcoopg/pulso-pvpc" target="_blank" rel="noopener">github.com/maarcoopg/pulso-pvpc</a>{M.generados(new Date(w.generado).toLocaleString(LOCALE, {timeZone: 'Europe/Madrid'}))}</p>
      </Cristal>
    </>
  );
}
