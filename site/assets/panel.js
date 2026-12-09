/* Capa de dashboard: menú con la sección activa, aparición de tarjetas al hacer scroll,
   cifras que cuentan hasta su valor y el panel «Ahorro frente al oráculo». ES2019, sin dependencias. */
(function () {
  'use strict';
  const quieto = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const $ = id => document.getElementById(id);
  const nf = dec => new Intl.NumberFormat('es-ES', {minimumFractionDigits: dec, maximumFractionDigits: dec});
  const valid = x => typeof x === 'number' && Number.isFinite(x);

  // --- Cifras que cuentan ---
  function cuenta(el) {
    const fin = parseFloat(el.dataset.cuenta), dec = parseInt(el.dataset.dec || '0', 10), f = nf(dec);
    if (!valid(fin) || el.dataset.contado) return;
    el.dataset.contado = '1';
    if (quieto) { el.textContent = f.format(fin); return; }
    const t0 = performance.now(), dur = 1100;
    const paso = now => {
      const p = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      el.textContent = f.format(fin * e);
      if (p < 1) requestAnimationFrame(paso); else el.textContent = f.format(fin);
    };
    requestAnimationFrame(paso);
  }

  // --- Aparición escalonada al entrar en pantalla ---
  const revela = [].slice.call(document.querySelectorAll('.p-revela'));
  const muestra = el => {
    el.classList.add('visto');
    if (el.dataset.cuenta) cuenta(el);
    [].forEach.call(el.querySelectorAll('[data-cuenta]'), cuenta);
  };
  revela.forEach(el => {
    const hermanos = [].filter.call(el.parentNode.children, x => x.classList.contains('p-revela'));
    el.style.setProperty('--i', String(Math.min(hermanos.indexOf(el), 6)));
  });
  // Solo se oculta lo que vaya a aparecer cuando el observador ya funciona: sin este script
  // (o si falla) todo se ve desde el principio.
  if ('IntersectionObserver' in window && !quieto) {
    const io = new IntersectionObserver(es => es.forEach(e => {
      if (e.isIntersecting) { io.unobserve(e.target); muestra(e.target); }
    }), {rootMargin: '0px 0px -8% 0px', threshold: 0.08});
    revela.forEach(el => {
      const r = el.getBoundingClientRect();
      if (r.top < window.innerHeight && r.bottom > 0) muestra(el); else io.observe(el);
    });
    document.documentElement.classList.add('revela-listo');
    // Red de seguridad: nada se queda oculto si el observador no llega a dispararse
    window.addEventListener('load', () => setTimeout(() => revela.forEach(el => {
      const r = el.getBoundingClientRect();
      if (!el.classList.contains('visto') && r.top < window.innerHeight) muestra(el);
    }), 1500));
  } else revela.forEach(muestra);
  [].forEach.call(document.querySelectorAll('.p-cifra [data-cuenta]'), cuenta);

  // --- Menú: sombra al bajar y sección activa ---
  const nav = document.querySelector('.p-nav');
  const enlaces = [].slice.call(document.querySelectorAll('.p-nav a[href^="#"]:not(.p-nav-marca)'));
  if (nav) {
    const sombra = () => nav.classList.toggle('bajado', window.scrollY > 8);
    window.addEventListener('scroll', sombra, {passive: true}); sombra();
  }
  if (enlaces.length && 'IntersectionObserver' in window) {
    const porId = {};
    enlaces.forEach(a => { porId[a.getAttribute('href').slice(1)] = a; });
    const activa = id => enlaces.forEach(a => {
      const si = a === porId[id];
      a.classList.toggle('activo', si);
      if (si) { a.setAttribute('aria-current', 'true'); a.scrollIntoView({block: 'nearest', inline: 'nearest'}); }
      else a.removeAttribute('aria-current');
    });
    const spy = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) activa(e.target.id); }),
      {rootMargin: '-45% 0px -50% 0px'});
    Object.keys(porId).forEach(id => { const s = $(id); if (s) spy.observe(s); });
  }

  // --- 03 · Ahorro frente al oráculo ---
  const or = $('oraculo'), nodo = $('or-datos');
  if (or && nodo) {
    let d;
    try { d = JSON.parse(nodo.textContent); } catch (e) { d = null; }
    if (d) {
      const botones = [].slice.call(or.querySelectorAll('button[data-k]'));
      const anillo = or.querySelector('.p-anillo .valor');
      const f1 = nf(1), pct = x => valid(x) ? f1.format(x * 100) + ' %' : '—';
      function pinta(k) {
        const t = d.titular[k];
        if (!t || !valid(t.captura)) return;
        botones.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.k === k)));
        anillo.style.strokeDashoffset = String(100 - Math.max(0, t.captura) * 100);
        $('or-captura').innerHTML = f1.format(t.captura * 100) + '<small>%</small>';
        $('or-ahorro').textContent = f1.format(t.ahorro);
        $('or-ahorro-h').textContent = '€/MWh de ' + f1.format(t.ahorro_oraculo) + ' posibles';
        $('or-acierto').textContent = pct(t.acierto);
        $('or-solape').textContent = 'solapado ≥ 50 %: ' + pct(t.solape_50);
        $('or-arrep').textContent = f1.format(t.arrepentimiento);
        const filas = Object.keys(d.modelos).map(m => ({m, n: d.modelos[m].nombre, r: d.modelos[m].k[k]}))
          .filter(x => x.r && valid(x.r.arrepentimiento)).sort((a, b) => a.r.arrepentimiento - b.r.arrepentimiento);
        const tope = Math.max.apply(null, filas.map(x => x.r.arrepentimiento).concat([1e-9]));
        const ul = $('or-barras');
        ul.textContent = '';
        filas.forEach(x => {  // nombres con textContent: nunca se interpretan como HTML
          const li = document.createElement('li'), sp = document.createElement('span');
          const i = document.createElement('i'), b = document.createElement('b');
          if (x.m === 'lgbm_meteo') li.className = 'yo';
          sp.textContent = x.n; i.style.setProperty('--v', (x.r.arrepentimiento / tope).toFixed(3));
          b.textContent = f1.format(x.r.arrepentimiento);
          li.append(sp, i, b); ul.appendChild(li);
        });
        const ph = d.por_horizonte[k] || {}, hs = Object.keys(ph).filter(h => valid(ph[h])).sort((a, b) => a - b);
        const lo = Math.min.apply(null, hs.map(h => ph[h])), hi = Math.max.apply(null, hs.map(h => ph[h]));
        $('or-horiz').innerHTML = hs.map(h => '<div class="p-barra" style="--v:' +
          (0.35 + 0.65 * (hi > lo ? (ph[h] - lo) / (hi - lo) : 1)).toFixed(3) + '"><b>' + f1.format(ph[h] * 100) +
          '%</b><i></i><span>D+' + h + '</span></div>').join('');
      }
      botones.forEach(b => b.addEventListener('click', () => pinta(b.dataset.k)));
      pinta((botones.find(b => b.getAttribute('aria-pressed') === 'true') || {dataset: {k: '3'}}).dataset.k);
    }
  }
})();
