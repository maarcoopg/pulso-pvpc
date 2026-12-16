// Contrato de site/data/web.json (lo escribe src/pulso/site/web.py) y utilidades de formato.
import {acertamosEn, webEn, etiqueta, ordinal} from '../i18n/datosEn';
import {IDIOMA, LOCALE, T} from '../i18n';

export type Hora = {t: string; label: string; v: number | null};
export type DiaHoy = {date: string; label: string; kind: string; source: string; pvpc: boolean; hours: Hora[]};
export type PuntoSerie = {t: string; v: number | null; lo: number | null; hi: number | null; tipo: 'publicado' | 'estimado'; h: number};
export type DiaProx = {
  date: string; label: string; etiqueta: string; estimado: boolean; media: number;
  baratas: string[]; franja_baratas: [number, number] | null; curva: (number | null)[];
};
export type FilaOraculo = {
  captura: number; ahorro: number; ahorro_oraculo: number; media: number; elegido: number; oraculo: number;
  acierto: number; solape_50: number; arrepentimiento: number; dias: number;
};
export type Oraculo = {
  periodo: {inicio: string; fin: string}; modelo: string;
  titular: Record<string, FilaOraculo | null>;
  por_horizonte: Record<string, Record<string, number | null>>;
  modelos_d2: Record<string, Record<string, FilaOraculo | null>>;
  coche: {kwh: number; horas: number; ahorro_anual_eur: number; ahorro_oraculo_anual_eur: number; nota?: string} | null;
};
export type Backtest = {
  horizontes: number[]; meses: {id: string; label: string}[];
  stats: Record<string, Record<string, unknown> & {cov_h: number}>; h0: number; m0: string;
};
type Cob = {cobertura: number | null; ancho: number | null; n: number};
export type Acertamos = {
  desde: string; hasta: string; n_dias: number; n_horas: number;
  modelos: {id: string; nombre: string; mae: number | null; principal: boolean}[];
  por_h: {h: number; mae: number | null; mae_ref: number | null; n: number}[];
  franja: Cob;
  dias: {
    date: string; label: string; horas: string[]; real: (number | null)[];
    pron: {h: number; run_date: string; run_label: string; yhat: (number | null)[]; lo: (number | null)[]; hi: (number | null)[];
      mae: number | null; mae_ref: number | null; dentro: number | null}[];
  }[];
  banda: {
    nominal: number; escala_dias: number; ventana_dias: number;
    backtest: {fija: Cob; adaptativa: Cob}; real: {publicada: Cob; adaptativa: Cob};
    por_mes: {mes: string; label: string; mae: number | null; fija: Cob; adaptativa: Cob}[];
    real_por_dia: {run_date: string; label: string; publicada: number | null; adaptativa: number | null}[];
    hoy: {metodo: string; escala: number | null; horizontes: Record<string, {abajo: number; arriba: number; n: number}>} | null;
  } | null;
};
export type Web = {
  generado: string; run_date: string; actualizado: string; corte: string; nominal: number; avisos: string[];
  autor: string; linkedin: string;
  hero: {skill: number; mae: number; mae_ref: number; horas: number; dias_test: number | null} | null;
  proximos: {titulo: string; lead: string; d1_publicado: boolean; serie: PuntoSerie[]; dias: DiaProx[]; ancho_franja: number | null};
  precision: {modelos: {id: string; nombre: string; descripcion: string; principal: boolean; mae: Record<string, number>}[]; skill: Record<string, number>} | null;
  cobertura: string | null;
  backtest: Backtest | null;
  calculadora: {sin_pvpc: boolean; con_pvpc: boolean; precision: string | null};
  hoy: {days: DiaHoy[]} | null;
  oraculo: Oraculo | null;
  periodo: string | null;
  acertamos?: boolean;
};

export async function cargarWeb(): Promise<Web> {
  const r = await fetch('/data/web.json', {cache: 'no-cache'});
  if (!r.ok) throw new Error('web.json ' + r.status);
  const w: Web = await r.json();
  return IDIOMA === 'en' ? webEn(w) : w;
}
export async function cargarAcertamos(): Promise<Acertamos> {
  const a = await json<Acertamos>('/data/acertamos.json');
  return IDIOMA === 'en' ? acertamosEn(a) : a;
}
/** 'vie 11 dic' y '02:00 (1ª)' en el idioma de la página. */
export const etiquetaDia = (s: string) => (IDIOMA === 'en' ? etiqueta(s) : s);
export const etiquetaHoras = (s: string) => (IDIOMA === 'en' ? ordinal(s) : s);

const cache = new Map<string, Promise<unknown>>();
export function json<T>(url: string): Promise<T> {
  if (!cache.has(url)) cache.set(url, fetch(url).then(r => { if (!r.ok) throw new Error(url); return r.json(); }));
  return cache.get(url) as Promise<T>;
}

export const valido = (x: unknown): x is number => typeof x === 'number' && Number.isFinite(x);
const nfs = new Map<number, Intl.NumberFormat>();
export function num(x: number | null | undefined, dec = 1): string {
  if (!valido(x)) return '—';
  if (!nfs.has(dec)) nfs.set(dec, new Intl.NumberFormat(LOCALE, {minimumFractionDigits: dec, maximumFractionDigits: dec}));
  return nfs.get(dec)!.format(x);
}
export const pct = (x: number | null | undefined, dec = 1) => (valido(x) ? num(x * 100, dec) + T.espPct + '%' : '—');
export const eur = (x: number, dec = 2) => T.eurA + num(x, dec) + T.eurD;
export const eurMwh = (x: number | null | undefined, dec = 1) => (IDIOMA === 'en' && valido(x) ? `€${num(x, dec)}/MWh` : `${num(x, dec)} €/MWh`);

const fmtHora = new Intl.DateTimeFormat(LOCALE, {timeZone: 'Europe/Madrid', hour: '2-digit', hourCycle: 'h23'});
const fmtDia = new Intl.DateTimeFormat(LOCALE, {timeZone: 'Europe/Madrid', weekday: 'short', day: 'numeric'});
export const horaMadrid = (t: string | number) => fmtHora.format(new Date(t));
export const diaMadrid = (t: string | number) => fmtDia.format(new Date(t));

export function saludo(ahora = new Date()): string {
  const h = Number(fmtHora.format(ahora));
  const s = T.inicio.saludos, mediodia = IDIOMA === 'en' ? 12 : 14, noche = IDIOMA === 'en' ? 18 : 21;
  return h < 6 ? s.noche : h < mediodia ? s.manana : h < noche ? s.tarde : s.noche;
}

// Lógica compartida con los tests (site/assets/hoy.js y ahorro.js, scripts clásicos).
type Tramo = {ini: number; fin: number; media: number};
export type ApiHoy = {
  elegirDia(days: DiaHoy[], ahora: number): {dia: DiaHoy; esHoy: boolean} | null;
  horaActual(dia: DiaHoy, ahora: number): number;
  terciles(vals: (number | null)[]): [number, number];
  nivel(x: number | null, t: [number, number]): '' | 'barato' | 'medio' | 'caro';
  tramosBaratos(dia: DiaHoy): Tramo[];
};
export type ResultadoCalc = {
  dia: string; inicio: string; fin: string; coste_mejor: number; coste_mejor_p10: number; coste_mejor_p90: number;
  coste_medio: number; coste_peor: number; ahorro_vs_medio: number; ahorro_vs_peor: number; pvpc: boolean;
};
export type ApiAhorro = {
  PRESETS: {id: string; name: string; kwh: number; hours: number}[];
  calcular(days: unknown[], kwh: number, horas: number, dias?: string[] | null): ResultadoCalc[];
  rango_horas(r: ResultadoCalc): string;
};
declare global { interface Window { PulsoHoy?: ApiHoy; PulsoAhorro?: ApiAhorro } }
