'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const a = require('../../site/assets/ahorro.js');
function day(n = 24, start = '2026-12-02T23:00:00Z') {
  return {date: start.slice(0, 10), hours: Array.from({length: n}, (_, i) => ({start_utc: new Date(Date.parse(start) + i * 3600000).toISOString(), spot: 100 + i, pvpc: null, spot_p10: 90 + i, spot_p90: 110 + i}))};
}
test('taxes, fallback and bands', () => {
  assert.ok(Math.abs(a.coste_eur(40, 150) - 6 * 1.0511 * 1.21) < 1e-12);
  const d = day(); let r = a.mejor_bloque_dia(d, 1, 2);
  assert.equal(r.pvpc, false); assert.equal(r.coste_mejor, 0.1005);
  assert.equal(r.coste_mejor_p10, 0.0905);
  d.hours.forEach(h => { h.pvpc = 200; }); r = a.mejor_bloque_dia(d, 1, 2);
  assert.equal(r.pvpc, true); assert.ok(Number.isNaN(r.coste_mejor_p10));
  assert.equal(r.coste_mejor, a.coste_eur(1, 200));
});
test('gaps, partial null PVPC, ties, boundaries, filters and no mutation', () => {
  const d = day(); d.hours.splice(1, 1); d.hours[0].spot = 1; d.hours[1].spot = 1;
  assert.equal(a.rango_horas(a.mejor_bloque_dia(d, 1, 2)), '02:00–04:00');
  d.hours[0].pvpc = 1;
  assert.equal(a.mejor_bloque_dia(d, 1, 2), null);
  assert.equal(a.mejor_bloque_dia(d, 1, 0), null);
  assert.equal(a.mejor_bloque_dia(d, 1, 24), null);
  assert.deepEqual(a.calcular([d], 1, 1, []), []);
  const e = day(); e.hours.forEach(h => {h.spot = 100;});
  assert.equal(a.rango_horas(a.mejor_bloque_dia(e, 1, 2)), '00:00–02:00');
  e.hours.slice(-2).forEach(h => { h.spot = -10; });
  e.hours.reverse(); const before = JSON.stringify(e);
  assert.equal(a.rango_horas(a.mejor_bloque_dia(e, 1, 2)), '22:00–24:00');
  assert.equal(JSON.stringify(e), before);
});
test('DST labels and real hours', () => {
  const spring = day(23, '2026-03-28T23:00:00Z'), autumn = day(25, '2026-10-24T22:00:00Z');
  assert.equal(a.rango_horas(a.mejor_bloque_dia(spring, 1, 3)), '00:00–04:00');
  assert.equal(a.rango_horas(a.mejor_bloque_dia(autumn, 1, 3)), '00:00–02:00 (2ª)');
  assert.equal(a.hora_local('2026-10-25T00:00:00Z'), '02:00 (1ª)');
  assert.equal(a.hora_local('2026-10-25T01:00:00Z'), '02:00 (2ª)');
  assert.equal(a.mejor_bloque_dia(autumn, 1, 25).horas_dia, 25);
  assert.equal(a.mejor_bloque_dia(spring, 1, 24), null);
});
test('browser export and optional container', () => {
  const context = {window: {}, document: {readyState: 'complete', getElementById: () => null}};
  vm.runInNewContext(fs.readFileSync(require.resolve('../../site/assets/ahorro.js'), 'utf8'), context);
  assert.equal(typeof context.window.PulsoAhorro.calcular, 'function');
});
test('accuracy metadata', () => {
  assert.equal(a.mae_horizonte({mae_by_horizon: {2: {mae: 21.3}}}, 2), 21.3);
  assert.ok(Number.isNaN(a.mae_horizonte(null, 2)));
});

test('DOM controls, presets, day selection, validation and fetch failure', async () => {
  class Element {
    constructor(tag, doc) { this.tag = tag; this.ownerDocument = doc; this.children = []; this.attrs = {}; this.events = {}; this.value = ''; this.text = ''; this.dataset = {}; }
    set textContent(value) { this.text = String(value); this.children = []; }
    get textContent() { return this.text + this.children.map(c => c.textContent).join(' '); }
    appendChild(n) { this.children.push(n); n.parent = this; if (this.tag === 'select' && this.children.length === 1) this.value = '0'; }
    getAttribute(k) { return this.attrs[k]; }
    querySelector(selector) { return ids[selector.slice(1)]; }
    querySelectorAll() { return this.all('button'); }
    setAttribute(k, v) { this.attrs[k] = v; }
    addEventListener(k, fn) { this.events[k] = fn; }
    remove() { this.parent.children = this.parent.children.filter(c => c !== this); }
    all(tag) { return this.children.flatMap(c => (c.tag === tag ? [c] : []).concat(c.all(tag))); }
  }
  const ids = {};
  const doc = {createElement: tag => new Element(tag, doc)};
  const root = new Element('section', doc), original = global.fetch;
  const d = day(); d.horizon = 1; d.label = 'jue 3 dic';
  root.dataset.forecast = 'data/custom.json';
  function existing(id, tag, parent = root) {
    const n = new Element(tag, doc); ids[id] = n; parent.appendChild(n); return n;
  }
  const select = existing('calc-preset', 'select');
  select.selectedOptions = [{dataset: {kwh: '40', hours: '6'}}];
  const inputs = [existing('calc-kwh', 'input'), existing('calc-horas', 'input')];
  inputs[0].value = '40'; inputs[1].value = '6';
  const days = existing('calc-dias', 'div');
  const buttons = ['todos', d.date, '2026-12-04'].map(date => {
    const b = new Element('button', doc); b.dataset.dia = date;
    b.setAttribute('aria-pressed', String(date === 'todos')); days.appendChild(b); return b;
  });
  existing('calc-aviso', 'div').textContent = 'Sin PVPC estimado';
  existing('calc-resultado', 'div');
  existing('calc-nota', 'p');
  const precision = existing('calc-precision', 'span', ids['calc-nota']);
  const pvpcDay = day(); pvpcDay.date = '2026-12-04'; pvpcDay.horizon = 2;
  pvpcDay.hours.forEach(h => { h.pvpc = 200; });
  let fetched;
  global.fetch = async url => { fetched = url; return {ok: true, json: async () => ({days: [d, pvpcDay]})}; };
  try {
    await a.mount(root);
    assert.equal(fetched, 'data/custom.json');
    assert.equal(ids['calc-aviso'].hidden, false);
    assert.equal(ids['calc-resultado'].children[0].className, 'p-dias');
    assert.match(root.textContent, /Sin PVPC estimado/);
    assert.match(root.textContent, /franja/);
    assert.equal(inputs[0].value, '40');
    select.selectedOptions = [{dataset: {kwh: '1', hours: '2'}}]; select.events.change();
    assert.equal(inputs[0].value, '1'); assert.equal(inputs[1].value, '2');
    buttons[1].events.click();
    assert.equal(buttons[1].attrs['aria-pressed'], 'true');
    assert.match(root.textContent, /mejor bloque, jue 3 dic/);
    assert.equal(ids['calc-resultado'].children[0].className, 'p-stats');
    assert.equal(ids['calc-resultado'].children[0].children.length, 3);
    buttons[2].events.click();
    assert.equal(ids['calc-aviso'].hidden, true);
    assert.match(ids['calc-nota'].textContent, /impuesto eléctrico/);
    assert.ok(ids['calc-nota'].children.includes(precision));
    inputs[1].value = '1.5'; inputs[1].events.input();
    assert.match(root.textContent, /Introduce una energía/);
    global.fetch = async () => ({ok: false, status: 404});
    await a.mount(root);
    assert.match(root.textContent, /No se han podido cargar/);
    assert.deepEqual(root.all('input'), inputs);
    assert.equal(root.all('select')[0], select);
  } finally { global.fetch = original; }
});
