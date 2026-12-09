/* Panel «Hoy en la luz». ES2019 sin dependencias; precios en EUR/MWh en los datos.
   Elige el día según la hora de Madrid del visitante (la web se regenera una vez al día). */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else {
    root.PulsoHoy = api;
    const boot = () => { const el = document.getElementById('hoy'); if (el) api.mount(el); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
  }
}(typeof window !== 'undefined' ? window : this, function () {
  'use strict';
  const H = 3600000;
  const fechaMadrid = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Madrid', year: 'numeric',
    month: '2-digit', day: '2-digit'});
  const valid = x => typeof x === 'number' && Number.isFinite(x);

  /* Día a mostrar: el de hoy en Madrid; si la web va atrasada, el último disponible. */
  function elegirDia(days, ahora) {
    const hoy = fechaMadrid.format(new Date(ahora));
    const exacto = days.find(d => d.date === hoy);
    if (exacto) return {dia: exacto, esHoy: true};
    const previos = days.filter(d => d.date < hoy);
    const dia = previos.length ? previos[previos.length - 1] : days[0];
    return dia ? {dia, esHoy: false} : null;
  }
  function horaActual(dia, ahora) {
    return dia.hours.findIndex(h => { const t = Date.parse(h.t); return ahora >= t && ahora < t + H; });
  }
  /* Umbrales de tercio del día: por debajo del primero, barato; por encima del segundo, caro. */
  function terciles(vals) {
    const v = vals.filter(valid).sort((a, b) => a - b);
    if (!v.length) return [NaN, NaN];
    const q = p => v[Math.min(v.length - 1, Math.floor(p * v.length))];
    return [q(1 / 3), q(2 / 3)];
  }
  function nivel(x, t) { return !valid(x) ? '' : x < t[0] ? 'barato' : x >= t[1] ? 'caro' : 'medio'; }
  /* Horas del tercio barato agrupadas en tramos seguidos: [{ini, fin, media}] (índices). */
  function tramosBaratos(dia) {
    const t = terciles(dia.hours.map(h => h.v)), out = [];
    dia.hours.forEach((h, i) => {
      if (nivel(h.v, t) !== 'barato') return;
      const u = out[out.length - 1];
      if (u && u.fin === i - 1) { u.fin = i; u.suma += h.v; } else out.push({ini: i, fin: i, suma: h.v});
    });
    return out.map(r => ({ini: r.ini, fin: r.fin, media: r.suma / (r.fin - r.ini + 1)}));
  }

  const nf = (dec) => new Intl.NumberFormat('es-ES', {minimumFractionDigits: dec, maximumFractionDigits: dec});
  function formato(dia) {
    return dia.pvpc
      ? {f: x => nf(3).format(x / 1000), u: '€/kWh', corto: '€/kWh'}
      : {f: x => nf(0).format(x), u: '€/MWh mayorista', corto: '€/MWh'};
  }
  /* 'HH' de la hora i; en la hora repetida de octubre conserva (1ª)/(2ª). */
  const hh = (dia, i) => i >= dia.hours.length ? '24' : dia.hours[i].label.replace(':00', '');

  function mount(el) {
    const nodo = document.getElementById('hoy-datos');
    let datos;
    try { datos = JSON.parse(nodo.textContent); } catch (e) { el.hidden = true; return; }
    if (!datos || !Array.isArray(datos.days) || !datos.days.length) { el.hidden = true; return; }
    const $ = id => document.getElementById(id);
    const rejilla = el.querySelector('.p-hoy-rejilla'), svg = $('hoy-svg'), punto = $('hoy-punto');
    const anillo = el.querySelector('.p-anillo .valor');
    const quieto = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const NS = 'http://www.w3.org/2000/svg', W = 480, ALTO = 150;
    let estado = null, mostrado = NaN, anim = 0;

    function cuenta(destino, fmt) {
      cancelAnimationFrame(anim);
      const desde = valid(mostrado) ? mostrado : destino * 0.6, t0 = performance.now(), dur = quieto ? 0 : 900;
      const paso = now => {
        const p = dur ? Math.min(1, (now - t0) / dur) : 1, e = 1 - Math.pow(1 - p, 3);
        mostrado = desde + (destino - desde) * e;
        $('hoy-precio').textContent = fmt.f(mostrado);
        if (p < 1) anim = requestAnimationFrame(paso);
      };
      anim = requestAnimationFrame(paso);
    }
    function color(n) { return n ? 'var(--' + (n === 'barato' ? 'chip' : n) + ')' : 'var(--azul)'; }

    function curva(dia, geo) {
      const n = dia.hours.length, partes = [];
      partes.push('<defs><linearGradient id="hoy-grad" x1="0" y1="0" x2="0" y2="1">' +
        '<stop offset="0" stop-color="var(--azul)" stop-opacity=".35"/>' +
        '<stop offset="1" stop-color="var(--azul)" stop-opacity="0"/></linearGradient></defs>');
      tramosBaratos(dia).forEach(r => {
        partes.push('<rect class="banda" x="' + (r.ini * W / n).toFixed(1) + '" y="0" width="' +
          ((r.fin - r.ini + 1) * W / n).toFixed(1) + '" height="' + ALTO + '"/>');
      });
      const pts = dia.hours.map((h, i) => [geo.x(i), geo.y(h.v)]).filter(p => valid(p[1]));
      if (pts.length > 1) {
        const linea = 'M0,' + pts[0][1].toFixed(1) + ' L' + pts.map(p => p[0].toFixed(1) + ',' +
          p[1].toFixed(1)).join(' L') + ' L' + W + ',' + pts[pts.length - 1][1].toFixed(1);
        partes.push('<path class="area" d="' + linea + ' L' + W + ',' + ALTO + ' L0,' + ALTO + ' Z"/>');
        partes.push('<path class="linea" pathLength="1" d="' + linea + '"/>');
      }
      partes.push('<line class="ahora" x1="0" x2="0" y1="0" y2="' + ALTO + '" visibility="hidden"/>');
      partes.push('<line class="guia" x1="0" x2="0" y1="0" y2="' + ALTO + '"/>');
      svg.innerHTML = partes.join('');
    }

    function lectura(i) {
      const {dia, fmt} = estado, h = dia.hours[i];
      if (!h) { $('hoy-lectura').textContent = ''; return; }
      $('hoy-lectura').textContent = h.label + ' · ' + (valid(h.v) ? fmt.f(h.v) + ' ' + fmt.corto : 'sin precio');
    }

    function pinta(ahora) {
      const sel = elegirDia(datos.days, ahora);
      if (!sel) { el.hidden = true; return; }
      const {dia, esHoy} = sel, i = esHoy ? horaActual(dia, ahora) : -1;
      const clave = dia.date + '|' + i;
      if (estado && estado.clave === clave) return;
      const nuevoDia = !estado || estado.dia !== dia;
      const fmt = formato(dia), vals = dia.hours.map(h => h.v).filter(valid), t = terciles(vals);
      const lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), n = dia.hours.length;
      const pad = (hi - lo) * 0.12 || 1;
      const geo = {x: k => (k + 0.5) * W / n, y: v => valid(v) ? ALTO - 6 - (v - lo + pad) / (hi - lo + 2 * pad) * (ALTO - 12) : NaN};
      estado = {clave, dia, fmt, i, geo};

      // Textos de cabecera según el día que se ve
      $('hoy-dia').textContent = (esHoy ? 'Hoy, ' : '') + dia.label;
      $('hoy-ahora-k').textContent = i >= 0 ? 'Ahora · ' + hh(dia, i) + '–' + hh(dia, i + 1) + ' h' : 'Media del día';
      $('hoy-lead').textContent = esHoy
        ? 'Precio de cada hora de hoy, con la hora actual y las horas más baratas del día.'
        : 'La web aún no tiene el precio de hoy: se muestra el último día disponible (' + dia.label + ').';
      $('hoy-fuente').textContent = 'Fuente: ' + dia.source + (dia.pvpc ? '. Término de energía sin impuestos.' : '.') +
        ' Barato, medio y caro comparan cada hora con el resto del día (tercios).';

      // Anillo: posición del precio actual entre el mínimo y el máximo del día
      const media = vals.reduce((a, b) => a + b, 0) / vals.length;
      const actual = i >= 0 && valid(dia.hours[i].v) ? dia.hours[i].v : media;
      const nv = i >= 0 ? nivel(actual, t) : '';
      const frac = hi > lo ? (actual - lo) / (hi - lo) : 0.5;
      el.style.setProperty('--hoy-color', color(nv));
      $('hoy-unidad').textContent = fmt.u;
      $('hoy-nivel').textContent = nv ? 'Precio ' + nv : '';
      const pon = () => { anillo.style.strokeDashoffset = String(100 - Math.max(4, frac * 100)); };
      if (nuevoDia && !quieto) requestAnimationFrame(() => requestAnimationFrame(pon)); else pon();
      cuenta(actual, fmt);

      const imin = dia.hours.findIndex(h => h.v === lo), imax = dia.hours.findIndex(h => h.v === hi);
      $('hoy-media').textContent = fmt.f(media); $('hoy-media-h').textContent = fmt.corto;
      $('hoy-min').textContent = fmt.f(lo); $('hoy-min-h').textContent = hh(dia, imin) + '–' + hh(dia, imin + 1) + ' h';
      $('hoy-max').textContent = fmt.f(hi); $('hoy-max-h').textContent = hh(dia, imax) + '–' + hh(dia, imax + 1) + ' h';

      if (nuevoDia) {
        curva(dia, geo);
        // Ejes con la duración real del día (23 o 25 h en los cambios de hora)
        $('hoy-ejes').innerHTML = dia.hours.map((h, k) => /^(00|06|12|18):00$/.test(h.label)
          ? '<span style="left:' + (k / n * 100).toFixed(2) + '%">' + h.label.slice(0, 2) + '</span>' : '')
          .join('') + '<span style="left:100%">24</span>';
        $('hoy-baratas').innerHTML = tramosBaratos(dia).map(r => '<span class="p-chip">' + hh(dia, r.ini) + '–' +
          hh(dia, r.fin + 1) + ' h · ' + fmt.f(r.media) + '</span>').join('') || '<span class="p-nota">—</span>';
      }
      const marca = svg.querySelector('.ahora');
      if (i >= 0 && valid(dia.hours[i].v)) {
        const x = geo.x(i), y = geo.y(dia.hours[i].v);
        marca.setAttribute('x1', x); marca.setAttribute('x2', x); marca.setAttribute('visibility', 'visible');
        punto.style.left = (x / W * 100) + '%'; punto.style.top = (y / ALTO * 100) + '%'; punto.hidden = false;
      } else { marca.setAttribute('visibility', 'hidden'); punto.hidden = true; }
      estado.lect = i >= 0 ? i : imin;
      lectura(estado.lect);
      rejilla.dataset.listo = '1';
    }

    // Lectura al pasar el dedo o el ratón por la curva
    function indice(ev) {
      const r = svg.getBoundingClientRect(), n = estado.dia.hours.length;
      return Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - r.left) / r.width * n)));
    }
    svg.addEventListener('pointermove', ev => {
      if (!estado) return;
      const k = indice(ev), guia = svg.querySelector('.guia'), x = estado.geo.x(k);
      guia.setAttribute('x1', x); guia.setAttribute('x2', x); guia.style.opacity = '.6';
      lectura(k);
    });
    let foco = -1;
    svg.addEventListener('keydown', ev => {
      if (!estado) return;
      const n = estado.dia.hours.length, paso = {ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1}[ev.key];
      if (ev.key === 'Home' || ev.key === 'End') foco = ev.key === 'Home' ? 0 : n - 1;
      else if (paso) foco = Math.max(0, Math.min(n - 1, (foco < 0 ? estado.lect : foco) + paso));
      else return;
      ev.preventDefault();
      const guia = svg.querySelector('.guia'), x = estado.geo.x(foco);
      guia.setAttribute('x1', x); guia.setAttribute('x2', x); guia.style.opacity = '.6';
      lectura(foco); svg.setAttribute('aria-valuetext', $('hoy-lectura').textContent);
    });
    svg.addEventListener('blur', () => { foco = -1; if (estado) { svg.querySelector('.guia').style.opacity = '0'; lectura(estado.lect); } });
    svg.addEventListener('pointerleave', () => {
      if (!estado) return;
      svg.querySelector('.guia').style.opacity = '0';
      lectura(estado.lect);
    });

    pinta(Date.now());
    setInterval(() => pinta(Date.now()), 30000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) pinta(Date.now()); });
  }

  return {elegirDia, horaActual, terciles, nivel, tramosBaratos, mount};
}));
