// Los JSON de site/data/ llevan textos en español (los escribe src/pulso/site/). Aquí se pasan a
// inglés al cargarlos, sin tocar los datos. Si la tubería cambia una frase, falla tests/site_js/i18n.test.js.
import type {Acertamos, Web} from '../lib/datos';

const DIAS: Record<string, string> = {lun: 'Mon', mar: 'Tue', mié: 'Wed', jue: 'Thu', vie: 'Fri', sáb: 'Sat', dom: 'Sun'};
const MESES: Record<string, string> = {
  ene: 'Jan', feb: 'Feb', mar: 'Mar', abr: 'Apr', may: 'May', jun: 'Jun', jul: 'Jul', ago: 'Aug', sep: 'Sep', oct: 'Oct', nov: 'Nov', dic: 'Dec',
};
const MESES_LARGOS: Record<string, string> = {
  enero: 'January', febrero: 'February', marzo: 'March', abril: 'April', mayo: 'May', junio: 'June', julio: 'July',
  agosto: 'August', septiembre: 'September', octubre: 'October', noviembre: 'November', diciembre: 'December',
};
const MODELOS: Record<string, [string, string]> = {
  lgbm_meteo: ['Pulso (with weather)', 'Direct LightGBM per horizon with weather forecasts'],
  lgbm_direct: ['Pulso v1 (no weather)', 'Direct LightGBM per horizon, without weather data'],
  lasso_ar: ['LASSO-AR', 'Autoregressive LASSO, inspired by LEAR'],
  persistence_last_day: ['Persistence baseline', 'repeats the last day of prices already published'],
  lag7_weekly: ['Weekly baseline', 'repeats the same day of the previous week'],
};
const FUENTES: Record<string, string> = {
  'PVPC real (REE)': 'Actual PVPC (REE)',
  'PVPC estimado con el precio ya publicado de OMIE': 'PVPC estimated from the price already published by OMIE',
  'Precio mayorista real (OMIE)': 'Actual wholesale price (OMIE)',
  'PVPC estimado con el pronóstico de Pulso': 'PVPC estimated from Pulso’s forecast',
  'Precio mayorista estimado con el pronóstico de Pulso': 'Wholesale price estimated from Pulso’s forecast',
};

/** 'vie 11 dic' → 'Fri 11 Dec'; 'dic 2025' → 'Dec 2025'. */
export function etiqueta(s: string): string {
  const d = /^(\S+) (\d+) (\S+)$/.exec(s);
  if (d && DIAS[d[1]] && MESES[d[3]]) return `${DIAS[d[1]]} ${d[2]} ${MESES[d[3]]}`;
  const m = /^(\S+) (\d{4})$/.exec(s);
  return m && MESES[m[1]] ? `${MESES[m[1]]} ${m[2]}` : s;
}
/** 'del 25 de noviembre de 2025 al 24 de…' → 'from 25 November 2025 to 24…' (también una fecha suelta). */
export const fechas = (s: string) => s
  .replace(/(\d+) de (\S+) de (\d{4})/g, (x, d, m, a) => (MESES_LARGOS[m] ? `${d} ${MESES_LARGOS[m]} ${a}` : x))
  .replace(/^del /, 'from ').replace(' al ', ' to ');
/** '1.234,5' → '1,234.5' */
const cifra = (s: string) => s.replace(/[.,]/g, c => (c === ',' ? '.' : ','));
/** Horas repetidas de octubre: '02:00 (1ª)' → '02:00 (1st)'. */
export const ordinal = (s: string) => s.replace(/\(1ª\)/g, '(1st)').replace(/\(2ª\)/g, '(2nd)');

const iso = (s: string) => new Date(s + 'T12:00:00Z');
const corta = (d: Date) => `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getUTCDay()]} ${d.getUTCDate()} ${Object.values(MESES)[d.getUTCMonth()]}`;
const larga = (s: string) => `${iso(s).getUTCDate()} ${Object.values(MESES_LARGOS)[iso(s).getUTCMonth()]} ${iso(s).getUTCFullYear()}`;

function aviso(s: string): string {
  let m = /^No se pudo leer (\S+?)(?: \((\w+)\))?(; se ignora|; se omite esa sección)?\.$/.exec(s);
  if (m) return `Could not read ${m[1]}${m[2] ? ` (${m[2]})` : ''}${!m[3] ? '' : m[3].includes('omite') ? '; that section is omitted' : '; it is ignored'}.`;
  m = /^(\S+) no tiene el formato esperado; se ignora\.$/.exec(s);
  if (m) return `${m[1]} does not have the expected format; it is ignored.`;
  return 'Some of the data could not be read; part of this page may be missing.';
}

export function cobertura(s: string | null): string | null {
  const m = s && /^La franja aspira al (\d+) %\. En el periodo de test cubre (?:un ([\d,.]+) %|entre un ([\d,.]+) % y un ([\d,.]+) %) según la antelación(.*)$/.exec(s);
  if (!m) return null;
  const resto = m[5], peor = /, y en (\S+ \d{4}) se quedó en un ([\d,.]+) %/.exec(resto);
  const base = `The range aims for ${m[1]}%. Over the test period it covers ${m[2] ? `${cifra(m[2])}%` : `between ${cifra(m[3])}% and ${cifra(m[4])}%`} depending on the lead time`;
  if (resto.startsWith(': el precio se movió más de lo que el modelo esperaba')) {
    return `${base}: the price moved more than the model expected${peor ? `, and in ${etiqueta(peor[1])} it dropped to ${cifra(peor[2])}%` : ''}. `
      + 'That is why the published range is now recalibrated every day with the recent error: see “Were we right?”.';
  }
  if (resto.startsWith(': es algo más ancha')) return `${base}: it is somewhat wider than necessary (conservative).`;
  return resto === ': está bien calibrada.' ? `${base}: it is well calibrated.` : null;
}

export function precisionPvpc(s: string | null): string | null {
  const m = s && /^La estimación del PVPC se equivoca de media ([\d,.]+) €\/MWh a 2 días vista \(([\d,.]+) céntimos por kWh\)(?: y ([\d,.]+) €\/MWh a 7 días)?\.$/.exec(s);
  return m ? `The PVPC estimate is off by €${cifra(m[1])}/MWh on average 2 days ahead (${cifra(m[2])} cents per kWh)${m[3] ? ` and €${cifra(m[3])}/MWh 7 days ahead` : ''}.` : null;
}

function cabeceraProximos(w: Web): {titulo: string; lead: string} {
  const hoy = iso(w.run_date), manana = corta(new Date(hoy.getTime() + 86400000));
  const veces = w.nominal % 10 === 0 ? `${w.nominal / 10} times out of 10` : `${w.nominal}% of the time`;
  return w.proximos.d1_publicado ? {
    titulo: 'Tomorrow’s published price and a forecast 2–7 days ahead.',
    lead: `The light line is tomorrow’s price (${manana}), already published by OMIE. The blue line is the forecast for the following days, with the range where the price should fall ${veces}.`,
  } : {
    titulo: 'A forecast 2–7 days ahead, with its uncertainty.',
    lead: `Price forecast for the next few days, with the range where it should fall ${veces}. At ${w.corte} on ${corta(hoy)} OMIE had not yet published the complete price for tomorrow (${manana}), so it is not shown today.`,
  };
}

const modelo = <M extends {id: string; nombre: string; descripcion?: string}>(m: M): M => {
  const t = MODELOS[m.id];
  return t ? {...m, nombre: t[0], ...(m.descripcion === undefined ? {} : {descripcion: t[1]})} : m;
};

export function webEn(w: Web): Web {
  return {
    ...w,
    actualizado: fechas(w.actualizado), avisos: [...new Set(w.avisos.map(aviso))],
    periodo: w.periodo && fechas(w.periodo), cobertura: cobertura(w.cobertura),
    proximos: {
      ...w.proximos, ...cabeceraProximos(w),
      dias: w.proximos.dias.map(d => ({...d, label: etiqueta(d.label),
        etiqueta: d.etiqueta.replace(/^estimado/, 'estimated').replace(/^publicado$/, 'published')})),
    },
    precision: w.precision && {...w.precision, modelos: w.precision.modelos.map(modelo)},
    backtest: w.backtest && {...w.backtest, meses: w.backtest.meses.map(m => ({...m, label: etiqueta(m.label)}))},
    calculadora: {...w.calculadora, precision: precisionPvpc(w.calculadora.precision)},
    hoy: w.hoy && {days: w.hoy.days.map(d => ({...d, label: etiqueta(d.label), source: FUENTES[d.source] ?? d.source,
      hours: d.hours.map(h => ({...h, label: ordinal(h.label)}))}))},
    oraculo: w.oraculo && {...w.oraculo, periodo: {inicio: larga(w.oraculo.periodo.inicio), fin: larga(w.oraculo.periodo.fin)},
      coche: w.oraculo.coche && {...w.oraculo.coche, nota: undefined}},
  };
}

export function acertamosEn(a: Acertamos): Acertamos {
  return {
    ...a, modelos: a.modelos.map(modelo),
    dias: a.dias.map(d => ({...d, label: etiqueta(d.label), horas: d.horas.map(ordinal),
      pron: d.pron.map(p => ({...p, run_label: etiqueta(p.run_label)}))})),
    banda: a.banda && {...a.banda, por_mes: a.banda.por_mes.map(m => ({...m, label: etiqueta(m.label)})),
      real_por_dia: a.banda.real_por_dia.map(d => ({...d, label: etiqueta(d.label)}))},
  };
}
