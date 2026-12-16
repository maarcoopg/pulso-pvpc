'use strict';
// Versión en inglés (web/src/i18n): rutas, diccionarios y traducción de los textos de los JSON.
// Node 22 carga los .ts quitando los tipos; que no falte ninguna clave lo garantiza `tsc`.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const I18N = '../../web/src/i18n/';
const WEB = require('../../site/data/web.json'), ACERTAMOS = require('../../site/data/acertamos.json');

// tildes, eñes y palabras españolas frecuentes; se quitan antes los nombres propios
const ESPANOL = /[áéíóúñ¿¡ªº«»]|\b(el|la|los|las|del|de|una|que|con|por|para|día|días|hora|horas|precio|estimado|publicado|semana|lun|mié|jue|vie|sáb|dom|ene|abr|ago|dic)\b/i;
const limpio = s => s.replace(/Marco Padilla Gómez|Red Eléctrica de España|ES: leer esta página en español|https?:\S+/g, '');

function recorrer(x, f, ruta = '') {
  if (typeof x === 'string' || typeof x === 'function') f(x, ruta);
  else if (x && typeof x === 'object') for (const k of Object.keys(x)) recorrer(x[k], f, `${ruta}.${k}`);
}

test('cada vista tiene su ruta en los dos idiomas y la ida y vuelta cuadra', async () => {
  const r = await import(I18N + 'rutas.ts');
  assert.equal(r.ruta('inicio', 'es'), '/'); assert.equal(r.ruta('inicio', 'en'), '/en');
  assert.equal(r.ruta('proximos', 'es'), '/proximos'); assert.equal(r.ruta('proximos', 'en'), '/en/proximos');
  for (const idioma of ['es', 'en']) for (const vista of r.VISTAS_ID) {
    assert.deepEqual(r.leerRuta(r.ruta(vista, idioma)), {idioma, vista});
    assert.deepEqual(r.leerRuta(r.ruta(vista, idioma) + '/'), {idioma, vista});
  }
  assert.deepEqual(r.leerRuta('/no-existe'), {idioma: 'es', vista: 'inicio'});
  assert.equal(r.vistaDeHash('#/proximos'), 'proximos'); assert.equal(r.vistaDeHash('#contenido'), null);
});

test('los diccionarios tienen las mismas claves y en el inglés no queda español', async () => {
  const {es} = await import(I18N + 'es.ts'), {en} = await import(I18N + 'en.ts');
  const claves = d => { const k = []; recorrer(d, (_, r) => k.push(r)); return k.sort(); };
  assert.deepEqual(claves(en), claves(es));
  recorrer(en, (x, ruta) => {
    // de las plantillas se miran solo los textos, no los nombres de los parámetros
    const s = limpio(String(x).replace(/^.*?=>/, '').replace(/\$\{[^}]*\}/g, ' '));
    assert.doesNotMatch(s, ESPANOL, ruta);
  });
});

test('los textos de los datos publicados salen todos en inglés', async () => {
  const {webEn, acertamosEn} = await import(I18N + 'datosEn.ts');
  const w = webEn(WEB), a = acertamosEn(ACERTAMOS);
  if (WEB.cobertura) assert.ok(w.cobertura, 'cambió la frase de cobertura');
  if (WEB.calculadora.precision) assert.ok(w.calculadora.precision, 'cambió la frase de precisión del PVPC');
  const codigo = /\.(id|tipo|kind|linkedin|url|modelo|m0|metodo)$/; // identificadores: no se muestran tal cual
  const mirar = (s, ruta) => { if (!codigo.test(ruta)) assert.doesNotMatch(limpio(s), ESPANOL, ruta); };
  recorrer(w, mirar); recorrer(a, mirar);
  assert.equal(w.hero, WEB.hero); assert.equal(w.proximos.serie, WEB.proximos.serie); // los números no se tocan
});

test('variantes de las frases de la tubería', async () => {
  const d = await import(I18N + 'datosEn.ts');
  assert.equal(d.etiqueta('mar 3 mar'), 'Tue 3 Mar'); assert.equal(d.etiqueta('ene 2026'), 'Jan 2026');
  assert.equal(d.fechas('del 25 de noviembre de 2025 al 24 de noviembre de 2026'), 'from 25 November 2025 to 24 November 2026');
  assert.equal(d.ordinal('02:00 (1ª)–02:00 (2ª)'), '02:00 (1st)–02:00 (2nd)');
  const ini = 'La franja aspira al 80 %. En el periodo de test cubre ';
  assert.equal(d.cobertura(ini + 'un 80,1 % según la antelación: está bien calibrada.'),
    'The range aims for 80%. Over the test period it covers 80.1% depending on the lead time: it is well calibrated.');
  assert.match(d.cobertura(ini + 'entre un 82,0 % y un 90,5 % según la antelación: es algo más ancha de lo necesario (conservadora).'),
    /between 82\.0% and 90\.5% .*somewhat wider than necessary/);
  assert.equal(d.precisionPvpc('La estimación del PVPC se equivoca de media 22 €/MWh a 2 días vista (2,2 céntimos por kWh).'),
    'The PVPC estimate is off by €22/MWh on average 2 days ahead (2.2 cents per kWh).');
  const base = {...WEB, run_date: '2026-12-31', avisos: ['No se pudo leer x.json (OSError); se ignora.', 'algo nuevo']};
  const pub = d.webEn({...base, proximos: {...WEB.proximos, d1_publicado: true}}), sin = d.webEn({...base, proximos: {...WEB.proximos, d1_publicado: false}});
  assert.match(pub.proximos.lead, /tomorrow’s price \(Fri 1 Jan\), already published/);
  assert.match(sin.proximos.lead, /on Thu 31 Dec OMIE had not yet published .*\(Fri 1 Jan\)/);
  assert.equal(pub.avisos[0], 'Could not read x.json (OSError); it is ignored.');
  assert.doesNotMatch(pub.avisos[1], ESPANOL);
});
