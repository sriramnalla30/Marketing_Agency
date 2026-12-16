/* Small drawing kit: DOM helpers, number formats, tooltip, SVG charts and the chart/table panel.
   No libraries and no network: the pages work when opened straight from disk. */
(function () {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg';

  /* ---------- DOM ---------- */
  function setAttrs(node, attrs) {
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k === 'html') node.innerHTML = v;
      else node.setAttribute(k, v === true ? '' : v);
    }
  }
  function add(node, kids) {
    for (const k of kids.flat(Infinity)) {
      if (k === null || k === undefined || k === false) continue;
      node.append(k instanceof Node ? k : document.createTextNode(String(k)));
    }
    return node;
  }
  const h = (tag, attrs, ...kids) => { const e = document.createElement(tag); setAttrs(e, attrs); return add(e, kids); };
  const s = (tag, attrs, ...kids) => { const e = document.createElementNS(NS, tag); setAttrs(e, attrs); return add(e, kids); };
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /* ---------- formats ---------- */
  const fmt = {
    int: (n) => (n === null || n === undefined ? '–' : Math.round(n).toLocaleString('en-US')),
    usd: (n, d = 0) => (n === null || n === undefined ? '–' : '$' + Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })),
    usd2: (n) => fmt.usd(n, 2),
    pct: (n, d = 1) => (n === null || n === undefined ? '–' : Number(n).toFixed(d) + '%'),
    compact: (n) => (n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : n >= 1e4 ? (n / 1e3).toFixed(1) + 'K' : fmt.int(n)),
    date: (iso) => (iso ? new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '–'),
    day: (iso) => (iso ? new Date(iso.slice(0, 10) + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '–'),
    secs: (ms) => (ms / 1000).toFixed(ms % 1000 === 0 ? 0 : 1) + ' s',
  };
  const ts = (iso) => Date.parse(iso + 'T00:00:00Z');

  /* ---------- tooltip ---------- */
  const tipEl = h('div', { id: 'tip', role: 'tooltip' });
  document.body.append(tipEl);
  function showTip(html, x, y) {
    tipEl.innerHTML = html;
    tipEl.style.opacity = '1';
    const r = tipEl.getBoundingClientRect();
    let left = x + 14, top = y + 14;
    if (left + r.width > window.innerWidth - 8) left = Math.max(8, x - r.width - 14);
    if (top + r.height > window.innerHeight - 8) top = Math.max(8, y - r.height - 14);
    tipEl.style.left = left + 'px';
    tipEl.style.top = top + 'px';
  }
  const hideTip = () => { tipEl.style.opacity = '0'; };
  function bindTip(node, html) {
    node.setAttribute('tabindex', '0');
    node.addEventListener('mousemove', (e) => showTip(html, e.clientX, e.clientY));
    node.addEventListener('mouseleave', hideTip);
    node.addEventListener('focus', () => { const b = node.getBoundingClientRect(); showTip(html, b.left + b.width / 2, b.top + b.height / 2); });
    node.addEventListener('blur', hideTip);
  }

  /* ---------- scales ---------- */
  function niceTicks(min, max, count = 5) {
    if (!(max > min)) max = min + 1;
    const raw = (max - min) / count, mag = Math.pow(10, Math.floor(Math.log10(raw))), norm = raw / mag;
    const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
    const out = [];
    for (let v = Math.floor(min / step) * step; v <= max + step * 0.999; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const linear = (d0, d1, r0, r1) => (v) => r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);

  /* ---------- marks ---------- */
  function marker(shape, cx, cy, r, color, hollow, extra) {
    const style = `fill:${color};` + (hollow ? `stroke:${color};` : '');
    const attrs = { class: 'mk' + (hollow ? ' hollow' : ''), style, ...extra };
    if (shape === 'diamond') { const q = r * 1.3; return s('path', { ...attrs, d: `M${cx} ${cy - q}L${cx + q} ${cy}L${cx} ${cy + q}L${cx - q} ${cy}Z` }); }
    if (shape === 'square') return s('rect', { ...attrs, x: cx - r * 0.95, y: cy - r * 0.95, width: r * 1.9, height: r * 1.9, rx: 1.5 });
    if (shape === 'triangle') { const q = r * 1.25; return s('path', { ...attrs, d: `M${cx} ${cy - q}L${cx + q} ${cy + q * 0.85}L${cx - q} ${cy + q * 0.85}Z` }); }
    return s('circle', { ...attrs, cx, cy, r });
  }

  /* ---------- charts ---------- */
  /* A row per category, every record a mark. o = {cats:[{key,label,sub,color}], items, cat(item), x(item), color(item), shape(item),
     hollow(item), tip(item), xLabel, xFormat, refs:[{x,label}], domain:[min,max]} */
  function strip(host, o) {
    host.replaceChildren();
    const W = Math.max(300, host.clientWidth || 640), narrow = W < 520;
    const m = { l: narrow ? 100 : 176, r: 20, t: 10, b: 46 }, band = o.band || 52, r = 5.5;
    const H = m.t + m.b + band * o.cats.length;
    const xs = o.items.map(o.x).filter((v) => v !== null && v !== undefined);
    const lo = o.domain ? o.domain[0] : 0;
    const hi = Math.max(o.domain ? o.domain[1] : 0, ...xs, ...(o.refs || []).map((q) => q.x)) * 1.04;
    const ticks = niceTicks(lo, hi, narrow ? 4 : 6);
    const X = linear(ticks[0], ticks[ticks.length - 1], m.l, W - m.r);
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': o.aria || '' });
    ticks.forEach((t) => {
      svg.append(s('line', { class: 'grid-l', x1: X(t), x2: X(t), y1: m.t, y2: H - m.b }), s('text', { x: X(t), y: H - m.b + 16, 'text-anchor': 'middle' }, o.xFormat ? o.xFormat(t) : t));
    });
    svg.append(s('line', { class: 'axis-l', x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    if (o.xLabel) svg.append(s('text', { x: (m.l + W - m.r) / 2, y: H - 6, 'text-anchor': 'middle' }, o.xLabel));
    (o.refs || []).forEach((q) => svg.append(s('line', { class: 'ref', x1: X(q.x), x2: X(q.x), y1: m.t, y2: H - m.b }), s('text', { class: 'ref-t', x: X(q.x) + 5, y: m.t + 11 }, q.label)));
    o.cats.forEach((c, i) => {
      const cy = m.t + band * i + band / 2;
      if (i) svg.append(s('line', { class: 'grid-l', x1: 0, x2: W - m.r, y1: m.t + band * i, y2: m.t + band * i, 'stroke-opacity': .6 }));
      svg.append(s('rect', { x: 0, y: cy - 7, width: 10, height: 10, rx: 3, style: `fill:${c.color}` }),
        s('text', { class: 'cat', x: 16, y: cy + 3 }, c.label), c.sub ? s('text', { x: 16, y: cy + 17 }, c.sub) : null);
      const placed = [];
      o.items.filter((it) => o.cat(it) === c.key && o.x(it) !== null && o.x(it) !== undefined).sort((a, b) => o.x(a) - o.x(b)).forEach((it) => {
        const px = X(o.x(it));
        let off = 0;
        for (const cand of [0, -11, 11, -22, 22]) {
          if (!placed.some((p) => Math.abs(p.x - px) < 2 * r + 2 && Math.abs(p.y - cand) < 2 * r + 2)) { off = cand; break; }
        }
        placed.push({ x: px, y: off });
        const mk = marker(o.shape ? o.shape(it) : 'circle', px, cy + off, r, o.color ? o.color(it) : c.color, o.hollow ? o.hollow(it) : false);
        bindTip(mk, o.tip(it));
        svg.append(mk);
      });
    });
    host.append(svg);
  }

  /* x = time, y = number */
  function scatter(host, o) {
    host.replaceChildren();
    const W = Math.max(300, host.clientWidth || 640), narrow = W < 520;
    const m = { l: narrow ? 46 : 58, r: 16, t: o.yLabel ? 30 : 10, b: 44 }, H = narrow ? 300 : 340, r = 5.5;
    const xs = o.items.map((it) => ts(o.x(it))), ys = o.items.map(o.y);
    const t0 = Math.min(...xs) - 5 * 864e5, t1 = Math.max(...xs) + 5 * 864e5;
    const yt = niceTicks(0, Math.max(...ys, ...(o.refs || []).map((q) => q.y)) * 1.05, 5);
    const X = linear(t0, t1, m.l, W - m.r), Y = linear(yt[0], yt[yt.length - 1], H - m.b, m.t);
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': o.aria || '' });
    yt.forEach((v) => svg.append(s('line', { class: 'grid-l', x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }), s('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }, o.yFormat(v))));
    svg.append(s('line', { class: 'axis-l', x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
    const d = new Date(t0); let cur = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1);
    const stepMonths = narrow ? 2 : 1;
    for (let n = 0; cur <= t1; n++) {
      if (n % stepMonths === 0) {
        const dd = new Date(cur);
        svg.append(s('line', { class: 'grid-l', x1: X(cur), x2: X(cur), y1: m.t, y2: H - m.b, 'stroke-opacity': .5 }),
          s('text', { x: X(cur), y: H - m.b + 16, 'text-anchor': 'middle' }, dd.toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' })));
      }
      const nd = new Date(cur); cur = Date.UTC(nd.getUTCFullYear(), nd.getUTCMonth() + 1, 1);
    }
    if (o.yLabel) svg.append(s('text', { x: 0, y: 12 }, o.yLabel));
    (o.refs || []).forEach((q) => svg.append(s('line', { class: 'ref', x1: m.l, x2: W - m.r, y1: Y(q.y), y2: Y(q.y) }), s('text', { class: 'ref-t', x: W - m.r - 4, y: Y(q.y) - 5, 'text-anchor': 'end' }, q.label)));
    o.items.forEach((it) => {
      const mk = marker(o.shape(it), X(ts(o.x(it))), Y(o.y(it)), r, o.color(it), o.hollow(it));
      bindTip(mk, o.tip(it));
      svg.append(mk);
    });
    host.append(svg);
  }

  /* horizontal bars: rows = [{label, sub, value, color, tip}] */
  function bars(host, o) {
    host.replaceChildren();
    const W = Math.max(300, host.clientWidth || 640), narrow = W < 520;
    const m = { l: narrow ? 100 : 176, r: 64, t: 6, b: 8 }, band = o.band || 30;
    const H = m.t + m.b + band * o.rows.length;
    const max = Math.max(...o.rows.map((r) => r.value), 1);
    const X = linear(0, max, m.l, W - m.r);
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': o.aria || '' });
    svg.append(s('line', { class: 'axis-l', x1: m.l, x2: m.l, y1: m.t, y2: H - m.b }));
    o.rows.forEach((r, i) => {
      const cy = m.t + band * i + band / 2, w = Math.max(2, X(r.value) - m.l);
      svg.append(s('text', { class: 'cat', x: m.l - 10, y: cy + 4, 'text-anchor': 'end' }, r.label));
      const bar = s('rect', { class: 'mk', x: m.l, y: cy - 8, width: w, height: 16, rx: 4, style: `fill:${r.color};stroke-width:0` });
      if (r.tip) bindTip(bar, r.tip);
      svg.append(bar, s('text', { x: m.l + w + 7, y: cy + 4 }, o.valueFormat(r.value)));
    });
    host.append(svg);
  }

  /* video viewers: every segment is a line from its start to its end second at the share of viewers who stayed */
  function segments(host, o) {
    host.replaceChildren();
    const W = Math.max(300, host.clientWidth || 640);
    const m = { l: 46, r: 16, t: 10, b: 44 }, H = 280;
    const xMax = Math.max(10000, ...o.items.map((i) => i.end));
    const X = linear(0, xMax, m.l, W - m.r), Y = linear(0, 100, H - m.b, m.t);
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': o.aria || '' });
    [0, 20, 40, 60, 80, 100].forEach((v) => svg.append(s('line', { class: 'grid-l', x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }), s('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }, v + '%')));
    for (let sec = 0; sec <= xMax / 1000; sec += 2) svg.append(s('text', { x: X(sec * 1000), y: H - m.b + 16, 'text-anchor': 'middle' }, sec + ' s'));
    svg.append(s('line', { class: 'axis-l', x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }),
      s('text', { x: (m.l + W - m.r) / 2, y: H - 6, 'text-anchor': 'middle' }, 'Seconds into the video'));
    o.items.forEach((it) => {
      const ln = s('line', { class: 'mk', x1: X(it.start), x2: X(it.end), y1: Y(it.kept), y2: Y(it.kept), style: `stroke:${it.color};stroke-width:7;stroke-linecap:round` });
      bindTip(ln, it.tip);
      svg.append(ln);
    });
    host.append(svg);
  }

  /* ---------- panel: a chart with a table view and a source line ---------- */
  function table(columns, rows) {
    return h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
      h('thead', {}, h('tr', {}, columns.map((c) => h('th', { class: c.align === 'r' ? 'r' : '' }, c.label)))),
      h('tbody', {}, rows.map((r) => h('tr', {}, columns.map((c) => {
        const v = c.get ? c.get(r) : r[c.key];
        return h('td', { class: c.align === 'r' ? 'r' : '' }, v instanceof Node ? v : (c.format ? c.format(v, r) : (v === null || v === undefined || v === '' ? '–' : v)));
      }))))));
  }
  function panel(o) {
    const host = h('div', { class: 'chart' });
    const tblHost = h('div', { class: 'tbl-wrap', hidden: true });
    let last = 0, view = 'chart';
    const draw = () => { if (view === 'chart') { host.replaceChildren(); o.chart(host); last = host.clientWidth; } };
    const bChart = h('button', { type: 'button', 'aria-pressed': 'true' }, 'Chart');
    const bTable = h('button', { type: 'button', 'aria-pressed': 'false' }, 'Table');
    const set = (v) => {
      view = v;
      bChart.setAttribute('aria-pressed', String(v === 'chart')); bTable.setAttribute('aria-pressed', String(v === 'table'));
      host.hidden = v !== 'chart'; tblHost.hidden = v !== 'table';
      if (v === 'table' && !tblHost.firstChild && o.table) tblHost.append(table(o.table.columns, o.table.rows));
      if (v === 'chart') draw();
    };
    bChart.addEventListener('click', () => set('chart')); bTable.addEventListener('click', () => set('table'));
    const root = h('section', { class: 'panel' },
      h('header', {}, h('div', {}, h('h3', {}, o.title), o.sub ? h('p', { class: 'sub' }, o.sub) : null),
        o.table ? h('div', { class: 'tools', role: 'group', 'aria-label': 'Show as' }, bChart, bTable) : null),
      host, o.legend || null, tblHost,
      o.source ? h('p', { class: 'src' }, 'Source: ', o.source.map((x, i) => [i ? ' · ' : '', h('code', {}, x)])) : null);
    new ResizeObserver(() => { if (host.clientWidth && Math.abs(host.clientWidth - last) > 1) draw(); }).observe(host);
    requestAnimationFrame(draw);
    return root;
  }

  window.Kit = { h, s, esc, fmt, ts, bindTip, hideTip, strip, scatter, bars, segments, table, panel, marker, niceTicks };
})();
