/* Plain ES2019; prices in EUR/MWh. Public pure API mirrors app/ahorro.py. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else {
    root.PulsoAhorro = api;
    const boot = () => { const el = document.getElementById('calc'); if (el) api.mount(el); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
  }
}(typeof window !== 'undefined' ? window : this, function () {
  'use strict';
  const FACTOR_IMPUESTOS = 1.0511 * 1.21;
  const PRESETS = [
    {id: 'coche', name: 'Coche eléctrico', kwh: 40, hours: 6},
    {id: 'lavadora', name: 'Lavadora', kwh: 1, hours: 2},
    {id: 'lavavajillas', name: 'Lavavajillas', kwh: 1.2, hours: 2},
    {id: 'bomba', name: 'Bomba de calor / ACS', kwh: 3, hours: 3},
    {id: 'personalizado', name: 'Personalizado', kwh: 5, hours: 3}
  ];
  const valid = x => typeof x === 'number' && Number.isFinite(x);
  const mean = xs => xs.length && xs.every(valid) ? xs.reduce((a, b) => a + b, 0) / xs.length : NaN;
  function coste_eur(kwh, precio, impuestos = true) { return kwh * precio / 1000 * (impuestos ? FACTOR_IMPUESTOS : 1); }
  const formatter = new Intl.DateTimeFormat('en-GB', {timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const dateFormatter = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit'});
  function hora_local(t) {
    const ms = new Date(t).getTime(), s = formatter.format(ms);
    if (formatter.format(ms + 3600000) === s) return s + ' (1ª)';
    if (formatter.format(ms - 3600000) === s) return s + ' (2ª)';
    return s;
  }
  function rango_horas(r) { return hora_local(r.inicio) + '–' + (dateFormatter.format(new Date(r.fin)) !== dateFormatter.format(new Date(r.inicio)) ? '24:00' : hora_local(r.fin)); }
  function mejor_bloque_dia(day, kwh, horas) {
    const rows = day.hours.slice().sort((a, b) => Date.parse(a.start_utc) - Date.parse(b.start_utc));
    if (!Number.isInteger(horas) || horas < 1 || horas > rows.length) return null;
    const pvpc = rows.some(r => valid(r.pvpc)), col = pvpc ? 'pvpc' : 'spot';
    let best = -1, low = Infinity, high = -Infinity;
    for (let i = 0; i <= rows.length - horas; i++) {
      const block = rows.slice(i, i + horas);
      if (!block.every((r, j) => Number.isFinite(Date.parse(r.start_utc)) && (!j || Date.parse(r.start_utc) - Date.parse(block[j - 1].start_utc) === 3600000))) continue;
      const m = mean(block.map(r => r[col]));
      if (!valid(m)) continue;
      if (m < low) { low = m; best = i; }
      if (m > high) high = m;
    }
    if (best < 0) return null;
    const cost = p => coste_eur(kwh, p, pvpc);
    const band = suffix => cost(mean(rows.slice(best, best + horas).map(r => r[col + suffix])));
    const r = {
      dia: day.date, inicio: new Date(rows[best].start_utc).toISOString(),
      fin: new Date(Date.parse(rows[best + horas - 1].start_utc) + 3600000).toISOString(),
      coste_mejor: cost(low), coste_mejor_p10: band('_p10'), coste_mejor_p90: band('_p90'),
      coste_medio: cost(mean(rows.map(r => r[col]).filter(valid))), coste_peor: cost(high),
      pvpc, horas_dia: rows.length
    };
    r.ahorro_vs_medio = r.coste_medio - r.coste_mejor;
    r.ahorro_vs_peor = r.coste_peor - r.coste_mejor;
    return r;
  }
  function calcular(days, kwh, horas, dias = null) {
    return days.filter(d => dias === null || dias.includes(d.date)).slice().sort((a, b) => a.date.localeCompare(b.date))
      .map(d => mejor_bloque_dia(d, kwh, horas)).filter(Boolean);
  }
  function mae_horizonte(resumen, h) {
    const map = resumen && resumen.mae_by_horizon;
    if (!map || Array.isArray(map) || typeof map !== 'object') return NaN;
    let v = map[h];
    if (v && typeof v === 'object') v = v.mae;
    return v === null || v === undefined || v === '' ? NaN : Number(v);
  }
  const num = (x, digits = 2) => x.toLocaleString('es-ES', {minimumFractionDigits: digits, maximumFractionDigits: digits});
  const eur = x => num(x) + ' €';
  // All remote strings enter the document as text, never HTML.
  async function mount(root, url = root.dataset.forecast || 'data/forecast.json') {
    const doc = root.ownerDocument;
    const select = root.querySelector('#calc-preset');
    const kwh = root.querySelector('#calc-kwh'), hours = root.querySelector('#calc-horas');
    const days = root.querySelector('#calc-dias'), aviso = root.querySelector('#calc-aviso');
    const output = root.querySelector('#calc-resultado');
    const nota = root.querySelector('#calc-nota'), precisionNode = root.querySelector('#calc-precision');
    function el(tag, cls, text, parent = output) {
      const n = doc.createElement(tag); n.className = cls;
      if (text !== undefined) n.textContent = text;
      parent.appendChild(n); return n;
    }
    output.textContent = '';
    const status = el('p', 'p-nota', 'Cargando precios…');
    let data;
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error('HTTP ' + response.status);
      data = await response.json();
      if (!Array.isArray(data.days) || !data.days.every(d => Array.isArray(d.hours))) throw new Error('Datos inválidos');
    } catch (error) { status.textContent = 'No se han podido cargar los precios. Inténtalo de nuevo más tarde.'; return; }
    const buttons = Array.from(days.querySelectorAll('button[data-dia]'));
    const active = buttons.find(b => b.getAttribute('aria-pressed') === 'true');
    let selected = active ? active.dataset.dia : 'todos';
    buttons.forEach(b => b.addEventListener('click', () => { selected = b.dataset.dia; render(); }));
    function render() {
      output.textContent = '';
      buttons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.dia === selected)));
      const energy = Number(kwh.value), duration = Number(hours.value);
      if (!valid(energy) || energy < 0.1 || energy > 200 || !Number.isInteger(duration) || duration < 1 || duration > 12) {
        el('p', 'p-nota', 'Introduce una energía entre 0,1 y 200 kWh y entre 1 y 12 horas seguidas.', output); return;
      }
      const results = calcular(data.days, energy, duration, selected === 'todos' ? null : [selected]);
      aviso.hidden = !results.some(r => !r.pvpc);
      if (!results.length) el('p', 'p-nota', `No hay precios suficientes para un bloque de ${duration} h en ese día.`);
      const list = el(selected === 'todos' ? 'ul' : 'div', selected === 'todos' ? 'p-dias' : 'p-stats');
      results.forEach(r => {
        const day = data.days.find(d => d.date === r.dia), h = day.horizon;
        const label = h <= 1 ? (r.pvpc ? 'mayorista publicado · PVPC estimado' : 'mayorista publicado') : `estimado D+${h}${r.pvpc ? '' : ' · mayorista'}`;
        const band = valid(r.coste_mejor_p10) && valid(r.coste_mejor_p90);
        if (selected === 'todos') {
          const row = el('li', 'p-dia', undefined, list);
          const title = el('div', 'd', day.label || day.date, row);
          el('i', '', label, title);
          const chips = el('div', 'p-chips', undefined, row);
          el('span', h >= 2 ? 'p-chip est' : 'p-chip', rango_horas(r), chips);
          const cost = el('div', 'm', eur(r.coste_mejor), row);
          el('span', '', `−${num(r.ahorro_vs_medio)} vs media · −${num(r.ahorro_vs_peor)} vs peor`, cost);
          if (band) el('span', '', `franja ${num(r.coste_mejor_p10)}–${num(r.coste_mejor_p90)} €`, cost);
        } else {
          function stat(value, caption) {
            const item = el('div', 'p-stat', undefined, list);
            el('b', '', value, item); el('span', '', caption, item);
          }
          stat(rango_horas(r), `mejor bloque, ${day.label || day.date} (${label})`);
          stat(eur(r.coste_mejor), 'coste en ese bloque' + (band ? ` · entre ${num(r.coste_mejor_p10)} y ${num(r.coste_mejor_p90)} €` : ''));
          stat(eur(r.ahorro_vs_medio), `menos que al precio medio del día (${eur(r.coste_medio)}) · ${eur(r.ahorro_vs_peor)} menos que el peor bloque (${eur(r.coste_peor)})`);
        }
      });
      const m2 = mae_horizonte(data.pvpc_accuracy, 2), m7 = mae_horizonte(data.pvpc_accuracy, 7);
      const precision = valid(m2) ? `Precisión: la estimación del PVPC se equivoca de media ${num(m2, 0)} €/MWh a 2 días vista (${num(m2 / 10, 1)} céntimos por kWh)${valid(m7) ? ` y ${num(m7, 0)} €/MWh a 7 días` : ''}.` : 'Aún no hay una validación publicada de la estimación del PVPC.';
      const tax = results.some(r => r.pvpc) ? 'con impuesto eléctrico (5,11 %) e IVA (21 %). Es solo el término de energía: no incluye potencia ni alquiler del contador.' : 'sin impuestos.';
      nota.textContent = `Coste = kWh × precio medio del bloque (€/MWh) / 1000, ${tax} El consumo se reparte por igual entre las horas del bloque. El bloque se busca dentro del día elegido, de 00:00 a 24:00, sin pasar a la madrugada siguiente; los días de cambio de hora cuentan sus 23 o 25 horas reales. La franja sale de los percentiles 10 y 90 de cada hora y es orientativa. `;
      precisionNode.textContent = precision;
      nota.appendChild(precisionNode);
    }
    function preset() {
      const option = select.selectedOptions[0];
      kwh.value = option.dataset.kwh || '5'; hours.value = option.dataset.hours || '3'; render();
    }
    select.addEventListener('change', preset); kwh.addEventListener('input', render); hours.addEventListener('input', render); render();
  }
  return {FACTOR_IMPUESTOS, PRESETS, coste_eur, mejor_bloque_dia, calcular, hora_local, rango_horas, mae_horizonte, mount};
}));
