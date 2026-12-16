// Rutas de la web: español en /x, inglés en /en/x (mismo slug). Solo la URL decide el idioma.
export type Idioma = 'es' | 'en';
export const VISTAS_ID = ['inicio', 'proximos', 'acertamos', 'calculadora', 'ahorro', 'precision', 'backtest', 'metodo'] as const;
export type VistaId = (typeof VISTAS_ID)[number];

const esVista = (x: string): x is VistaId => (VISTAS_ID as readonly string[]).includes(x);

export function ruta(id: VistaId, idioma: Idioma): string {
  const base = idioma === 'en' ? '/en' : '';
  return id === 'inicio' ? base || '/' : `${base}/${id}`;
}

export function leerRuta(pathname: string): {idioma: Idioma; vista: VistaId} {
  const partes = pathname.replace(/\.html$/, '').split('/').filter(Boolean);
  const idioma = partes[0] === 'en' ? 'en' : 'es';
  const id = partes[idioma === 'en' ? 1 : 0] ?? 'inicio';
  return {idioma, vista: esVista(id) ? id : 'inicio'};
}

/** Enlaces antiguos (#/proximos): la vista a la que apuntaban, o null si el hash no es una vista. */
export function vistaDeHash(hash: string): VistaId | null {
  const id = hash.replace(/^#\/?/, '');
  return esVista(id) ? id : null;
}
