'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const h = require('../../site/assets/hoy.js');
const H = 3600000;
function dia(date, startUtc, vals) {
  return {date, label: date, hours: vals.map((v, i) => ({t: new Date(Date.parse(startUtc) + i * H).toISOString(),
    label: String(i).padStart(2, '0') + ':00', v}))};
}
const d1 = dia('2026-12-09', '2026-12-08T23:00:00Z', Array.from({length: 24}, (_, i) => 100 + (i % 12) * 10));
const d2 = dia('2026-12-10', '2026-12-09T23:00:00Z', Array.from({length: 24}, () => 80));
test('elige el día de Madrid y la hora actual', () => {
  let s = h.elegirDia([d1, d2], Date.parse('2026-12-09T22:30:00Z')); // 23:30 en Madrid
  assert.equal(s.dia.date, '2026-12-09'); assert.equal(s.esHoy, true);
  assert.equal(h.horaActual(s.dia, Date.parse('2026-12-09T22:30:00Z')), 23);
  s = h.elegirDia([d1, d2], Date.parse('2026-12-09T23:00:00Z')); // medianoche en Madrid
  assert.equal(s.dia.date, '2026-12-10'); assert.equal(h.horaActual(s.dia, Date.parse('2026-12-09T23:00:00Z')), 0);
  s = h.elegirDia([d1, d2], Date.parse('2026-12-12T10:00:00Z')); // web atrasada: último día
  assert.equal(s.dia.date, '2026-12-10'); assert.equal(s.esHoy, false);
  s = h.elegirDia([d2], Date.parse('2026-12-09T10:00:00Z')); // antes del primer día
  assert.equal(s.dia.date, '2026-12-10'); assert.equal(s.esHoy, false);
  assert.equal(h.elegirDia([], Date.now()), null);
});
test('tercios y tramos baratos', () => {
  const t = h.terciles(d1.hours.map(x => x.v));
  assert.equal(h.nivel(100, t), 'barato'); assert.equal(h.nivel(210, t), 'caro'); assert.equal(h.nivel(null, t), '');
  const r = h.tramosBaratos(d1);
  assert.deepEqual(r.map(x => [x.ini, x.fin]), [[0, 3], [12, 15]]);
  assert.equal(r[0].media, 115);
  // día plano: nada es más barato que el resto
  assert.deepEqual(h.tramosBaratos(d2), []);
});
