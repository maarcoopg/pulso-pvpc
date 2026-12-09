import {CloudSun, Database, FlaskConical, Receipt} from 'lucide-react';
import {Cabecera, Cristal} from '../comp/ui';
import type {Web} from '../lib/datos';

export default function Metodo({w}: {w: Web}) {
  const puntos = [
    {I: FlaskConical, t: 'Backtest walk-forward «as-of»', d: `${w.periodo ? w.periodo[0].toUpperCase() + w.periodo.slice(1) : 'Durante un año'}, cada día se reconstruye solo con los datos que estaban publicados a las ${w.corte}, se reentrena cada 28 días y los hiperparámetros se fijaron antes del año de test, sin mirarlo.`},
    {I: Database, t: 'Qué predice', d: 'El precio horario del mercado diario español (OMIE, €/MWh) de D+2 a D+7. D+1 no se predice: se muestra el precio publicado por OMIE cuando ya está completo a la hora del corte.'},
    {I: CloudSun, t: 'Meteorología sin trampa', d: 'Viento, sol y temperatura entran como la previsión que existía al corte (corridas anteriores de ECMWF), nunca como lo que pasó después. A D+7 esa previsión aún no está publicada, así que ese día depende casi solo del histórico de precios.'},
    {I: Receipt, t: 'No es una factura ni una recomendación', d: 'El PVPC añade peajes, cargos, impuestos y una parte ligada a futuros. Las gráficas muestran el precio mayorista; la calculadora usa un PVPC estimado a partir de él y solo el término de energía (sin potencia, alquiler de contador ni bono social). 100 €/MWh = 0,10 €/kWh.'},
  ];
  return (
    <>
      <Cabecera kicker="06 · Método y límites" titulo="Cómo se ha hecho y qué no promete." />
      <div className="rejilla dos">
        {puntos.map(p => (
          <Cristal key={p.t} className="metodo"><span className="kpi-icono"><p.I size={18} /></span><h3>{p.t}</h3><p>{p.d}</p></Cristal>
        ))}
      </div>
      <Cristal className="fuentes">
        <h3>Fuentes</h3>
        <ul>
          <li>Precios del mercado diario: <a href="https://www.omie.es" target="_blank" rel="noopener">OMIE</a> (Operador del Mercado Ibérico de Energía).</li>
          <li>Previsión meteorológica: <a href="https://open-meteo.com" target="_blank" rel="noopener">Open-Meteo</a> (modelo ECMWF IFS, archivo de corridas anteriores).</li>
          <li>Demanda y PVPC: <a href="https://www.ree.es/es/datos/apidatos" target="_blank" rel="noopener">REData, Red Eléctrica de España</a>.</li>
          <li>Los datos pertenecen a sus titulares y se usan según sus condiciones de uso; este proyecto no está afiliado a ninguno de ellos.</li>
        </ul>
        <p className="nota mono">Código: <a href="https://github.com/maarcoopg/pulso-pvpc" target="_blank" rel="noopener">github.com/maarcoopg/pulso-pvpc</a> · datos generados {new Date(w.generado).toLocaleString('es-ES', {timeZone: 'Europe/Madrid'})}</p>
      </Cristal>
    </>
  );
}
