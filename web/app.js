/* Панель рынка квартир Кишинёва. Все расчёты — в браузере из data.json. */
(() => {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const fmt = (v, d = 0) => v == null || isNaN(v) ? '—' : v.toLocaleString('ru-RU', { maximumFractionDigits: d, minimumFractionDigits: d });
  const fpct = (v) => v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + v.toLocaleString('ru-RU', { maximumFractionDigits: 1, minimumFractionDigits: 1 }) + '%';
  const pct = (a, b) => (a && b ? (a / b - 1) * 100 : null);
  const css = (n) => getComputedStyle($('.viz-root')).getPropertyValue(n).trim();
  const MONTHS = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const MONTHS_FULL = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь'];

  const DIMS = [
    { key: 'rooms', name: 'Комнаты', filter: true },
    { key: 'loc', name: 'Район', filter: true },
    { key: 'fund', name: 'Жилой фонд', filter: true },
    { key: 'condition', name: 'Состояние', filter: true },
    { key: 'building', name: 'Тип здания', filter: true },
    { key: 'author', name: 'Автор', filter: true },
    { key: 'floorB', name: 'Этаж', filter: true },
    { key: 'floorsB', name: 'Этажность дома', filter: true },
    { key: 'areaB', name: 'Площадь' },
    { key: 'layout', name: 'Планировка', filter: true },
    { key: 'bathroom', name: 'Санузлы' },
    { key: 'balcony', name: 'Балконы' },
    { key: 'parking', name: 'Парковка' },
    { key: 'living_room', name: 'Ливинг' },
    { key: 'developer', name: 'Застройщик', filter: true },
  ];
  const ORDER = { // порядок групп, где он важен
    rooms: ['Комната', '1-комн.', '2-комн.', '3-комн.', '4-комн.', '5+ комн.'],
    floorB: ['Подвал / цоколь', '1-й', '2–5', '6–9', '10–16', '17+'],
    floorsB: ['1–5 этажей', '6–9 этажей', '10–16 этажей', '17+ этажей'],
    areaB: ['до 30 м²', '30–40 м²', '40–50 м²', '50–60 м²', '60–75 м²', '75–90 м²', '90–120 м²', '120+ м²'],
  };

  let D, ADS = [], dayDate = [], state;

  // ---------- подготовка данных ----------
  function num(label) { const n = parseInt(label, 10); return isNaN(n) ? null : n; }
  function floorBucket(fl) {
    if (!fl) return null;
    if (/подвал|цоколь/i.test(fl)) return 'Подвал / цоколь';
    const n = num(fl); if (n == null) return null;
    return n <= 1 ? '1-й' : n <= 5 ? '2–5' : n <= 9 ? '6–9' : n <= 16 ? '10–16' : '17+';
  }
  function floorsBucket(fl) {
    const n = num(fl); if (n == null) return null;
    return n <= 5 ? '1–5 этажей' : n <= 9 ? '6–9 этажей' : n <= 16 ? '10–16 этажей' : '17+ этажей';
  }
  function areaBucket(a) {
    return a < 30 ? 'до 30 м²' : a < 40 ? '30–40 м²' : a < 50 ? '40–50 м²' : a < 60 ? '50–60 м²' : a < 75 ? '60–75 м²' : a < 90 ? '75–90 м²' : a < 120 ? '90–120 м²' : '120+ м²';
  }

  function prepare() {
    const c = Object.fromEntries(D.cols.map((k, i) => [k, i]));
    const L = D.labels;
    const lab = (k, v) => (v == null ? null : (L[k] && L[k][String(v)]) || String(v));
    const base = new Date(D.base + 'T00:00:00');
    for (let i = 0; i <= D.today; i++) dayDate.push(new Date(base.getTime() + i * 864e5));
    ADS = D.ads.map((r) => {
      const a = { id: r[c.id], area: r[c.area], first: r[c.first], last: r[c.last], active: !!r[c.active],
        prices: r[c.prices], dev: r[c.dev], med: r[c.med], n: r[c.n], flag: r[c.flag], title: r[c.title], street: r[c.street],
        lat: c.lat != null ? r[c.lat] : null, lon: c.lon != null ? r[c.lon] : null };
      for (const k of ['loc', 'rooms', 'fund', 'condition', 'building', 'author', 'layout', 'bathroom', 'balcony', 'parking', 'living_room', 'developer'])
        a[k] = lab(k, r[c[k]]);
      const fl = lab('floor', r[c.floor]), fls = lab('floors', r[c.floors]);
      a.floor = fl ? fl.trim() : null; a.floors = fls ? fls.trim() : null;
      a.floorB = floorBucket(a.floor); a.floorsB = floorsBucket(a.floors); a.areaB = areaBucket(a.area);
      a.price = a.prices[a.prices.length - 1][1];
      a.ppm = ppm(a, a.price);
      return a;
    });
  }
  function ppm(a, price) {
    const v = price / a.area;
    return price < 5000 || v < 200 || v > 8000 ? null : v;
  }
  function priceOn(a, day) {
    const p = a.prices; let j = 0;
    while (j + 1 < p.length && p[j + 1][0] <= day) j++;
    return p[j][1];
  }
  function quant(sorted, q) {
    if (!sorted.length) return null;
    const i = (sorted.length - 1) * q, lo = Math.floor(i), hi = Math.min(lo + 1, sorted.length - 1);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
  }
  const median = (arr) => quant(arr.slice().sort((x, y) => x - y), 0.5);

  // ---------- фильтры ----------
  function matches(a, except) {
    for (const [k, set] of Object.entries(state.sel)) {
      if (k === except || !set.size) continue;
      if (!set.has(a[k])) return false;
    }
    const f = state.num;
    if (f.areaMin && a.area < f.areaMin) return false;
    if (f.areaMax && a.area > f.areaMax) return false;
    if (f.priceMin && a.price < f.priceMin) return false;
    if (f.priceMax && a.price > f.priceMax) return false;
    return true;
  }

  function sortGroups(key, entries) {
    const ord = ORDER[key];
    if (ord) return entries.sort((x, y) => ord.indexOf(x[0]) - ord.indexOf(y[0]));
    return entries.sort((x, y) => y[1] - x[1] || String(x[0]).localeCompare(String(y[0]), 'ru'));
  }

  function buildFilters() {
    const box = $('#filters'); box.innerHTML = '';
    for (const dim of DIMS.filter((d) => d.filter)) {
      const counts = {};
      for (const a of ADS) if (a.active && a[dim.key] != null) counts[a[dim.key]] = (counts[a[dim.key]] || 0) + 1;
      const groups = sortGroups(dim.key, Object.entries(counts));
      if (!groups.length) continue;
      const dd = document.createElement('div'); dd.className = 'dd';
      const btn = document.createElement('button'); btn.type = 'button';
      const menu = document.createElement('div'); menu.className = 'menu';
      const acts = document.createElement('div'); acts.className = 'acts';
      const clr = document.createElement('button'); clr.type = 'button'; clr.textContent = 'Сбросить';
      acts.append(clr); menu.append(acts);
      const set = state.sel[dim.key];
      const refreshBtn = () => {
        btn.textContent = dim.name + (set.size ? ` · ${set.size === 1 ? [...set][0] : set.size}` : '') + ' ▾';
        btn.classList.toggle('active', set.size > 0);
      };
      for (const [g, n] of groups) {
        const l = document.createElement('label');
        const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = set.has(g);
        cb.onchange = () => { cb.checked ? set.add(g) : set.delete(g); refreshBtn(); update(); };
        const t = document.createElement('span'); t.textContent = g;
        const cn = document.createElement('span'); cn.className = 'cnt'; cn.textContent = fmt(n);
        l.append(cb, t, cn); menu.append(l);
      }
      clr.onclick = () => { set.clear(); menu.querySelectorAll('input').forEach((i) => (i.checked = false)); refreshBtn(); update(); };
      btn.onclick = (e) => { e.stopPropagation(); document.querySelectorAll('.dd.open').forEach((o) => o !== dd && o.classList.remove('open')); dd.classList.toggle('open'); };
      menu.onclick = (e) => e.stopPropagation();
      refreshBtn(); dd.append(btn, menu); box.append(dd);
    }
    const rng = (label, kMin, kMax, unit) => {
      const w = document.createElement('div'); w.className = 'range-in';
      const mk = (k, ph) => { const i = document.createElement('input'); i.type = 'number'; i.placeholder = ph; i.min = 0;
        i.oninput = () => { state.num[k] = parseFloat(i.value) || null; clearTimeout(i._t); i._t = setTimeout(update, 300); }; return i; };
      w.append(label + ' ', mk(kMin, 'от'), '–', mk(kMax, 'до'), ' ' + unit); return w;
    };
    box.append(rng('Площадь', 'areaMin', 'areaMax', 'м²'), rng('Цена', 'priceMin', 'priceMax', '€'));
    const reset = document.createElement('button'); reset.className = 'reset'; reset.textContent = 'Сбросить всё';
    reset.onclick = () => { initState(); buildFilters(); update(); };
    box.append(reset);
    document.addEventListener('click', () => document.querySelectorAll('.dd.open').forEach((o) => o.classList.remove('open')));
  }

  // ---------- ряды ----------
  function dailySeries(list, from) {
    const to = D.today, buckets = Array.from({ length: to - from + 1 }, () => []);
    for (const a of list) {
      const s = Math.max(a.first, from), e = Math.min(a.last, to);
      if (s > e) continue;
      const p = a.prices; let j = 0;
      for (let d = s; d <= e; d++) {
        while (j + 1 < p.length && p[j + 1][0] <= d) j++;
        const v = ppm(a, p[j][1]);
        if (v) buckets[d - from].push(v);
      }
    }
    return buckets.map((b, i) => {
      b.sort((x, y) => x - y);
      const d = dayDate[from + i];
      return { x: from + i, label: `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`,
        tick: `${d.getDate()} ${MONTHS[d.getMonth()]}`, median: quant(b, 0.5), p25: quant(b, 0.25), p75: quant(b, 0.75), n: b.length };
    });
  }
  function monthlySeries(list, from) {
    const months = []; // [{start,end,key}]
    const d0 = dayDate[from], dT = dayDate[D.today];
    let y = d0.getFullYear(), m = d0.getMonth();
    while (y < dT.getFullYear() || (y === dT.getFullYear() && m <= dT.getMonth())) {
      const s = Math.round((new Date(y, m, 1) - dayDate[0]) / 864e5), e = Math.round((new Date(y, m + 1, 0) - dayDate[0]) / 864e5);
      months.push({ s: Math.max(s, from), e: Math.min(e, D.today), y, m, vals: [] });
      m++; if (m > 11) { m = 0; y++; }
    }
    for (const a of list) {
      for (const mo of months) {
        if (a.first > mo.e || a.last < mo.s) continue;
        const v = ppm(a, priceOn(a, Math.min(mo.e, a.last)));
        if (v) mo.vals.push(v);
      }
    }
    return months.map((mo) => {
      mo.vals.sort((x, y) => x - y);
      return { x: mo.e, label: `${MONTHS_FULL[mo.m]} ${mo.y}`, tick: `${MONTHS[mo.m]} ${String(mo.y).slice(2)}`,
        median: quant(mo.vals, 0.5), p25: quant(mo.vals, 0.25), p75: quant(mo.vals, 0.75), n: mo.vals.length, partial: mo.e === D.today };
    });
  }
  const series = (list) => {
    const from = Math.max(0, D.today - state.range);
    return state.gran === 'day' ? dailySeries(list, from) : monthlySeries(list, from);
  };

  // ---------- Chart.js ----------
  const charts = {};
  const crosshair = {
    id: 'crosshair',
    afterDatasetsDraw(chart) {
      const act = chart.tooltip && chart.tooltip.getActiveElements();
      if (!act || !act.length) return;
      const x = act[0].element.x, { top, bottom } = chart.chartArea, ctx = chart.ctx;
      ctx.save(); ctx.strokeStyle = css('--text-secondary'); ctx.globalAlpha = 0.5; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke(); ctx.restore();
    },
  };
  const refLine = {
    id: 'refLine',
    afterDraw(chart, _a, opts) {
      if (opts.index == null || opts.index < 0) return;
      const xs = chart.scales.x, x = xs.getPixelForValue(opts.index), { top, bottom } = chart.chartArea, ctx = chart.ctx;
      if (x < chart.chartArea.left || x > chart.chartArea.right) return;
      ctx.save(); ctx.strokeStyle = css('--text-secondary'); ctx.lineWidth = 1.5; ctx.setLineDash([6, 4]);
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = css('--text-secondary'); ctx.font = '11px system-ui'; ctx.textAlign = x > chart.chartArea.right - 130 ? 'right' : 'left';
      ctx.fillText(opts.text, x + (ctx.textAlign === 'right' ? -6 : 6), top + 10); ctx.restore();
    },
  };
  const barLabels = {
    id: 'barLabels',
    afterDatasetsDraw(chart) {
      const ctx = chart.ctx, meta = chart.getDatasetMeta(0);
      ctx.save(); ctx.fillStyle = css('--text-primary'); ctx.font = '12px system-ui'; ctx.textBaseline = 'middle';
      meta.data.forEach((bar, i) => ctx.fillText(fmt(chart.data.datasets[0].data[i]), bar.x + 6, bar.y));
      ctx.restore();
    },
  };
  function baseOpts() {
    const grid = css('--grid'), tx = css('--text-secondary');
    return {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { display: false },
        tooltip: { backgroundColor: css('--surface-1'), titleColor: css('--text-primary'), bodyColor: css('--text-primary'),
          borderColor: css('--border'), borderWidth: 1, padding: 10, boxPadding: 4, usePointStyle: true } },
      scales: {
        x: { grid: { display: false }, border: { color: grid }, ticks: { color: tx, maxRotation: 0, autoSkipPadding: 18 } },
        y: { grid: { color: grid }, border: { display: false }, ticks: { color: tx, callback: (v) => fmt(v) } },
      },
    };
  }
  function draw(id, cfg) { if (charts[id]) charts[id].destroy(); charts[id] = new Chart($('#' + id), cfg); }
  const alpha = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };

  // ---------- отрисовка ----------
  function update() {
    const list = ADS.filter((a) => matches(a));
    const active = list.filter((a) => a.active && a.ppm);
    const ser = series(list);
    const daily = state.gran === 'day' ? ser : dailySeries(list, Math.max(0, D.today - 31));
    const last = daily[daily.length - 1] || {};
    const back = (n) => (daily.length > n ? daily[daily.length - 1 - n].median : null);
    const tracking = D.tracking_since;

    // плитки
    const tile = (label, value, delta) => `<div class="tile"><div class="label">${label}</div><div class="value">${value}</div>${delta ? `<div class="delta">${delta}</div>` : ''}</div>`;
    $('#tiles').innerHTML =
      tile('В продаже сейчас', fmt(active.length), 'уникальных квартир') +
      tile('Медиана, € за м²', fmt(last.median), `25–75 %: ${fmt(last.p25)}–${fmt(last.p75)}`) +
      tile('Изменение за 7 дней', fpct(pct(last.median, back(7))), 'медианы € за м²') +
      tile('Изменение за 30 дней', fpct(pct(last.median, back(30))), D.today - tracking < 30 ? 'частично восстановлено' : 'медианы € за м²') +
      tile('Медианная цена квартиры', fmt(median(active.map((a) => a.price))) + ' €', `площадь: медиана ${fmt(median(active.map((a) => a.area)))} м²`);

    // время
    const s1 = css('--series-1');
    const labels = ser.map((p) => p.tick);
    const tIdx = ser.findIndex((p) => p.x >= tracking);
    const timeOpts = baseOpts();
    timeOpts.plugins.refLine = { index: tIdx > 0 ? tIdx : null, text: 'начало наблюдений' };
    timeOpts.plugins.tooltip.filter = (it) => it.datasetIndex === 2;
    timeOpts.plugins.tooltip.callbacks = {
      title: (it) => ser[it[0].dataIndex].label + (ser[it[0].dataIndex].partial ? ' (месяц идёт)' : ''),
      label: (it) => { const p = ser[it.dataIndex]; return [`Медиана: ${fmt(p.median)} €/м²`, `25–75 %: ${fmt(p.p25)}–${fmt(p.p75)}`, `Объявлений: ${fmt(p.n)}`]; },
    };
    timeOpts.elements = { point: { radius: 0, hoverRadius: 5, hoverBorderWidth: 2, hoverBorderColor: css('--surface-1') } };
    draw('timeChart', {
      type: 'line', plugins: [crosshair, refLine],
      data: { labels, datasets: [
        { data: ser.map((p) => p.p25), borderWidth: 0, pointRadius: 0, pointHoverRadius: 0, fill: false },
        { data: ser.map((p) => p.p75), borderWidth: 0, pointRadius: 0, pointHoverRadius: 0, fill: '-1', backgroundColor: alpha(s1, 0.1) },
        { data: ser.map((p) => p.median), borderColor: s1, backgroundColor: s1, borderWidth: 2, borderCapStyle: 'round', borderJoinStyle: 'round', tension: 0.2,
          pointRadius: state.gran === 'month' ? 4 : 0, pointBorderColor: css('--surface-1'), pointBorderWidth: 2 },
      ] },
      options: timeOpts,
    });
    $('#timeNote').textContent = tIdx > 0
      ? `Слева от пунктирной линии значения восстановлены по истории цен объявлений, которые всё ещё в продаже: проданные раньше квартиры в них не попали, поэтому это приблизительная оценка.`
      : '';

    const cOpts = baseOpts();
    cOpts.plugins.refLine = { index: tIdx > 0 ? tIdx : null, text: '' };
    cOpts.plugins.tooltip.callbacks = { title: (it) => ser[it[0].dataIndex].label, label: (it) => `Объявлений: ${fmt(it.raw)}` };
    draw('countChart', {
      type: 'line', plugins: [crosshair, refLine],
      data: { labels, datasets: [{ data: ser.map((p) => p.n), borderColor: s1, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.2 }] },
      options: cOpts,
    });

    drawMap(active);
    drawBreakdown(list);
    drawImbalances(active);
  }

  function drawBreakdown(list) {
    const key = state.dim, dimName = DIMS.find((d) => d.key === key).name;
    // текущее значение по группам; фильтр по самому параметру не применяем
    const all = ADS.filter((a) => matches(a, key));
    const groups = {};
    for (const a of all) if (a.active && a.ppm && a[key] != null) (groups[a[key]] = groups[a[key]] || []).push(a);
    let rows = Object.entries(groups).map(([g, arr]) => [g, arr.length, median(arr.map((a) => a.ppm))]).filter((r) => r[1] >= 5);
    rows = ORDER[key] ? sortGroups(key, rows) : rows.sort((x, y) => y[1] - x[1]).slice(0, 25).sort((x, y) => y[2] - x[2]);
    // изменение за 30 дней
    const d30 = D.today - 30;
    const ch = {};
    for (const [g] of rows) {
      const arr = groups[g].concat(all.filter((a) => !a.active && a[key] === g && a.first <= d30 && a.last >= d30));
      const old = arr.filter((a) => a.first <= d30 && a.last >= d30).map((a) => ppm(a, priceOn(a, d30))).filter(Boolean);
      ch[g] = old.length >= 5 ? pct(median(arr.filter((a) => a.active).map((a) => a.ppm)), median(old)) : null;
    }
    $('#barBox').style.height = Math.max(160, rows.length * 30 + 40) + 'px';
    const s1 = css('--series-1');
    const o = baseOpts();
    o.indexAxis = 'y';
    o.interaction = { mode: 'nearest', axis: 'y', intersect: false };
    o.layout = { padding: { right: 56 } };
    o.scales = {
      x: { grid: { color: css('--grid') }, border: { display: false }, ticks: { color: css('--text-secondary'), callback: (v) => fmt(v) } },
      y: { grid: { display: false }, border: { color: css('--grid') }, ticks: { color: css('--text-primary'), autoSkip: false } },
    };
    o.plugins.tooltip.callbacks = {
      label: (it) => { const r = rows[it.dataIndex]; return [`Медиана: ${fmt(r[2])} €/м²`, `Объявлений: ${fmt(r[1])}`, `За 30 дней: ${fpct(ch[r[0]])}`]; },
    };
    draw('barChart', {
      type: 'bar', plugins: [barLabels],
      data: { labels: rows.map((r) => r[0]), datasets: [{ data: rows.map((r) => r[2]), backgroundColor: s1, maxBarThickness: 20,
        borderRadius: { topRight: 4, bottomRight: 4 }, borderSkipped: 'start' }] },
      options: o,
    });
    $('#breakSub').textContent = `${dimName}: медиана € за м² по объявлениям в продаже (группы от 5 объявлений). Наведите на столбец, чтобы увидеть изменение за 30 дней.`;

    // динамика 5 крупнейших групп
    const top = Object.entries(groups).sort((x, y) => y[1].length - x[1].length).slice(0, 5).map((e) => e[0]);
    const ordered = ORDER[key] ? sortGroups(key, top.map((g) => [g, 0])).map((e) => e[0]) : top;
    const colors = ['--series-1', '--series-2', '--series-3', '--series-4', '--series-5'].map(css);
    const sers = ordered.map((g) => series(all.filter((a) => a[key] === g)));
    const lab = sers[0] ? sers[0].map((p) => p.tick) : [];
    const ref = sers[0] ? sers[0] : [];
    const tIdx = ref.findIndex((p) => p.x >= D.tracking_since);
    const lo = baseOpts();
    lo.plugins.refLine = { index: tIdx > 0 ? tIdx : null, text: 'начало наблюдений' };
    lo.plugins.tooltip.callbacks = {
      title: (it) => ref[it[0].dataIndex].label,
      label: (it) => `${ordered[it.datasetIndex]}: ${fmt(it.raw)} €/м² (${fmt(sers[it.datasetIndex][it.dataIndex].n)} объявл.)`,
    };
    lo.plugins.tooltip.itemSort = (a, b) => b.raw - a.raw;
    draw('dimTimeChart', {
      type: 'line', plugins: [crosshair, refLine],
      data: { labels: lab, datasets: sers.map((s, i) => ({ data: s.map((p) => (p.n >= 3 ? p.median : null)), borderColor: colors[i], backgroundColor: colors[i],
        borderWidth: 2, pointRadius: state.gran === 'month' ? 4 : 0, pointHoverRadius: 5, pointBorderColor: css('--surface-1'), pointBorderWidth: 2, tension: 0.2, spanGaps: true })) },
      options: lo,
    });
    $('#dimLegend').innerHTML = ordered.map((g, i) => `<span><i style="background:${colors[i]}"></i>${escapeHtml(g)}</span>`).join('');
  }


  // ---------- карта ----------
  const RAMP = ['#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e']; // светлее — дешевле
  const LAT0 = 47.02, KX = 111320 * Math.cos((LAT0 * Math.PI) / 180), KY = 110540;
  const toXY = (lat, lon) => [lon * KX, lat * KY];
  const toLL = (x, y) => [y / KY, x / KX];
  const HEX_DIRS = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];
  let map, tileLayer, mapLayer, labels = [], fitted = false, lastActive = [];
  const HEX_STEPS = [60, 90, 130, 180, 250, 350, 500, 700, 1000, 1500, 2200];
  const metersPerPx = () => (156543.03 * Math.cos((LAT0 * Math.PI) / 180)) / 2 ** map.getZoom();
  // «Авто»: зона на экране всегда примерно 46 px — при приближении зоны дробятся до отдельных домов
  function hexDia() {
    if (state.hex !== 'auto') return state.hex;
    const want = 46 * metersPerPx();
    return HEX_STEPS.reduce((best, v) => (Math.abs(Math.log(v / want)) < Math.abs(Math.log(best / want)) ? v : best), HEX_STEPS[0]);
  }
  // прячем подписи, которые налезают на подпись более крупного района
  function placeLabels() {
    const placed = [];
    for (const m of labels.slice().sort((a, b) => b._n - a._n)) {
      const el = m.getElement(); if (!el) continue;
      const p = map.latLngToContainerPoint(m.getLatLng()), w = m._w, h = 28;
      const box = [p.x - w / 2, p.y - h / 2, p.x + w / 2, p.y + h / 2];
      const hit = placed.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1]);
      el.style.display = hit ? 'none' : '';
      if (!hit) placed.push(box);
    }
  }
  const isDark = () => {
    const t = document.documentElement.dataset.theme;
    return t ? t === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  };
  function hexOf(x, y, s) {
    const q = ((Math.sqrt(3) / 3) * x - y / 3) / s, r = ((2 / 3) * y) / s;
    let rx = Math.round(q), rz = Math.round(r), ry = Math.round(-q - r);
    const dx = Math.abs(rx - q), dy = Math.abs(ry + q + r), dz = Math.abs(rz - r);
    if (dx > dy && dx > dz) rx = -ry - rz; else if (dy <= dz) rz = -rx - ry;
    return [rx, rz];
  }
  const hexCenter = (q, r, s) => [s * Math.sqrt(3) * (q + r / 2), s * 1.5 * r];
  function hexCorners(q, r, s) {
    const [cx, cy] = hexCenter(q, r, s), out = [];
    for (let i = 0; i < 6; i++) { const a = (Math.PI / 180) * (60 * i + 30); out.push([cx + s * Math.cos(a), cy + s * Math.sin(a)]); }
    return out;
  }
  function initMap() {
    map = L.map('map', { scrollWheelZoom: false, zoomControl: true, attributionControl: true, preferCanvas: false }).setView([47.015, 28.84], 12);
    map.on('click focus', () => map.scrollWheelZoom.enable());
    map.on('mouseout', () => map.scrollWheelZoom.disable());
    map.on('zoomend', () => (state.hex === 'auto' ? drawMap(lastActive) : placeLabels()));
    map.on('moveend', placeLabels);
    setTiles();
  }
  function setTiles() {
    if (tileLayer) return;
    // OpenStreetMap; приглушается фильтром в style.css, чтобы не спорить с цветом зон
    tileLayer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">участники OpenStreetMap</a>',
    }).addTo(map);
  }
  function breaksFor(values) {
    const v = values.slice().sort((a, b) => a - b), out = [];
    for (let i = 1; i < RAMP.length; i++) out.push(Math.round(quant(v, i / RAMP.length) / 50) * 50);
    return out;
  }
  const colorFor = (v, br) => { let i = 0; while (i < br.length && v >= br[i]) i++; return (isDark() ? RAMP.slice().reverse() : RAMP)[i]; };

  function drawMap(active) {
    lastActive = active;
    if (!window.L) { $('#map').innerHTML = '<p class="sub" style="padding:16px">Карта не загрузилась (нет доступа к библиотеке карт).</p>'; return; }
    if (!map) initMap();
    setTiles();
    if (mapLayer) map.removeLayer(mapLayer);
    mapLayer = L.layerGroup().addTo(map);
    const pts = active.filter((a) => a.lat && a.lon && a.ppm);
    const dia = hexDia(), s = dia / Math.sqrt(3);
    const minN = dia >= 500 ? 3 : dia >= 180 ? 2 : 1;
    const cells = new Map(), locs = new Map();
    for (const a of pts) {
      const [x, y] = toXY(a.lat, a.lon), [q, r] = hexOf(x, y, s), k = q + ',' + r;
      let c = cells.get(k); if (!c) cells.set(k, (c = { q, r, vals: [], loc: {} }));
      c.vals.push(a.ppm); c.loc[a.loc] = (c.loc[a.loc] || 0) + 1;
      let l = locs.get(a.loc); if (!l) locs.set(a.loc, (l = { vals: [], lat: [], lon: [] }));
      l.vals.push(a.ppm); l.lat.push(a.lat); l.lon.push(a.lon);
    }
    const locMed = new Map([...locs].map(([k, l]) => [k, median(l.vals)]));
    for (const c of cells.values()) {
      c.vals.sort((x, y) => x - y);
      c.med = quant(c.vals, 0.5); c.p25 = quant(c.vals, 0.25); c.p75 = quant(c.vals, 0.75);
      c.main = Object.entries(c.loc).sort((x, y) => y[1] - x[1])[0][0];
    }
    const byLoc = state.mapColor === 'loc';
    const shown = [...cells.values()].filter((c) => c.vals.length >= minN);
    const br = breaksFor(byLoc ? [...locs].filter(([, l]) => l.vals.length >= 10).map(([k]) => locMed.get(k)) : shown.map((c) => c.med));
    const surface = css('--surface-1');

    for (const c of shown) {
      const v = byLoc ? locMed.get(c.main) : c.med;
      const poly = L.polygon(hexCorners(c.q, c.r, s).map(([x, y]) => toLL(x, y)), {
        color: surface, weight: 1, fillColor: colorFor(v, br), fillOpacity: 0.72,
      });
      poly.bindTooltip(
        byLoc
          ? `<b>${escapeHtml(c.main)}: ${fmt(locMed.get(c.main))} €/м²</b><br>в этой зоне: ${fmt(c.med)} €/м², ${fmt(c.vals.length)} объявл.`
          : `<b>${fmt(c.med)} €/м²</b><br>${escapeHtml(c.main)} · ${fmt(c.vals.length)} объявл.<br>25–75 %: ${fmt(c.p25)}–${fmt(c.p75)}`,
        { sticky: true, className: 'hex-tip', direction: 'top', offset: [0, -6] });
      if (!byLoc && dia / metersPerPx() >= 44) {
        const dark = RAMP.indexOf(colorFor(v, br)) >= 4;   // на тёмной заливке — белый текст
        mapLayer.addLayer(L.marker(toLL(...hexCenter(c.q, c.r, s)), { interactive: false, keyboard: false,
          icon: L.divIcon({ className: 'hex-val' + (dark ? ' on-dark' : ''), html: `<div>${fmt(c.med)}</div>`, iconSize: [0, 0] }) }));
      }
      poly.on('mouseover', () => poly.setStyle({ weight: 2, color: css('--text-primary') }));
      poly.on('mouseout', () => poly.setStyle({ weight: 1, color: surface }));
      mapLayer.addLayer(poly);
    }

    // границы районов: только рёбра между закрашенными зонами разных районов
    const segs = [], border = css('--text-primary'), shownKeys = new Map(shown.map((c) => [c.q + ',' + c.r, c]));
    for (const c of shown) {
      const corners = hexCorners(c.q, c.r, s);
      for (const [dq, dr] of HEX_DIRS.slice(0, 3)) {   // каждое ребро — один раз
        const nb = shownKeys.get(c.q + dq + ',' + (c.r + dr));
        if (!nb || nb.main === c.main) continue;
        const [nx, ny] = hexCenter(c.q + dq, c.r + dr, s);
        const two = corners.map((p) => [p, (p[0] - nx) ** 2 + (p[1] - ny) ** 2]).sort((a, b) => a[1] - b[1]).slice(0, 2);
        segs.push(two.map(([p]) => toLL(p[0], p[1])));
      }
    }
    mapLayer.addLayer(L.polyline(segs, { color: border, weight: 2, opacity: 0.7, interactive: false }));

    // подписи районов
    labels = [];
    for (const [k, l] of locs) {
      if (l.vals.length < 10) continue;
      const ll = [median(l.lat), median(l.lon)];
      const html = `<div>${escapeHtml(k)}<small>${fmt(locMed.get(k))} €/м²</small></div>`;
      const m = L.marker(ll, { icon: L.divIcon({ className: 'map-label', html, iconSize: [0, 0] }), interactive: false, keyboard: false });
      m._n = l.vals.length; m._w = Math.max(k.length * 7, 64);
      labels.push(m); mapLayer.addLayer(m);
    }

    placeLabels();
    if (!fitted && pts.length) {
      const la = pts.map((a) => a.lat).sort((x, y) => x - y), lo = pts.map((a) => a.lon).sort((x, y) => x - y);
      map.fitBounds([[quant(la, 0.02), quant(lo, 0.02)], [quant(la, 0.98), quant(lo, 0.98)]], { padding: [10, 10] });
      fitted = true;
    }

    // легенда
    const ramp = isDark() ? RAMP.slice().reverse() : RAMP;
    const lab = (i) => (i === 0 ? `до ${fmt(br[0])}` : i === br.length ? `от ${fmt(br[i - 1])}` : `${fmt(br[i - 1])}–${fmt(br[i])}`);
    $('#mapLegend').innerHTML = `<span class="ttl">€ за м²${byLoc ? ' (медиана района)' : ' (медиана зоны)'}</span>` +
      ramp.map((col, i) => `<span class="sw"><i style="background:${col}"></i><span>${lab(i)}</span></span>`).join('');
    $('#mapNote').textContent = `Размер зоны сейчас: ${dia >= 1000 ? fmt(dia / 1000, 1) + ' км' : fmt(dia) + ' м'}${state.hex === 'auto' ? ' (в режиме «Авто» зоны дробятся при приближении, на крупном масштабе в каждой видна её цена)' : ''}. Закрашены зоны, где ${minN === 1 ? 'есть хотя бы одно объявление' : `не меньше ${minN} объявлений`}. Наведите на зону, чтобы увидеть цену и число объявлений; колесо мыши масштабирует карту после клика по ней.`;
    $('#mapSub').textContent = `Медиана € за м² по ${fmt(pts.length)} объявлениям в продаже${pts.length < active.length ? ` (у ${fmt(active.length - pts.length)} нет точки на карте)` : ''}. Линиями выделены районы, подписи — их медианная цена и число объявлений.`;
  }

  function escapeHtml(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

  function drawImbalances(active) {
    const want = state.side === 'cheap' ? -1 : 1;
    const sus = (a) => (a.dev <= -0.55 ? 1 : 0); // подозрительно дешёвые — в конец списка
    const rows = active.filter((a) => a.flag === want)
      .sort((x, y) => sus(x) - sus(y) || (want < 0 ? x.dev - y.dev : y.dev - x.dev)).slice(0, 300);
    const thr = D.thresholds[state.side === 'cheap' ? 'cheap' : 'expensive'] * 100;
    $('#imbSub').textContent = `${state.side === 'cheap' ? 'Дешевле' : 'Дороже'} медианы похожих квартир (те же комнаты, район, фонд, состояние) на ${thr}% и больше. Найдено с учётом фильтров: ${fmt(active.filter((a) => a.flag === want).length)}.`;
    const color = css(want < 0 ? '--cheap' : '--expensive');
    $('#imbTable').innerHTML = `<thead><tr><th>Квартира</th><th>Район</th><th>Состояние</th><th class="num">Площадь</th><th class="num">Цена, €</th>
      <th class="num">€/м²</th><th class="num">Медиана похожих</th><th class="num">Отклонение</th><th class="num">Похожих</th><th>В продаже с</th></tr></thead><tbody>` +
      rows.map((a) => {
        const d = dayDate[a.first];
        const warn = a.dev <= -0.55 ? ' <span class="warn" title="Слишком дёшево — возможна ошибка в цене или площади">⚠️</span>' : '';
        return `<tr><td><a href="https://999.md/ru/${a.id}" target="_blank" rel="noopener">${escapeHtml(a.title || a.id)}</a>${warn}</td>
        <td>${escapeHtml(a.loc || '—')}</td><td>${escapeHtml(a.condition || '—')}</td><td class="num">${fmt(a.area)}</td>
        <td class="num">${fmt(a.price)}</td><td class="num">${fmt(a.ppm)}</td><td class="num">${fmt(a.med)}</td>
        <td class="num"><span class="dot" style="background:${color}"></span>${fpct(a.dev * 100)}</td><td class="num">${fmt(a.n)}</td>
        <td>${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}</td></tr>`;
      }).join('') + '</tbody>';
    if (!rows.length) $('#imbTable').innerHTML += '<tbody><tr><td colspan="10" class="sub">Под выбранные фильтры ничего не нашлось.</td></tr></tbody>';
  }

  // ---------- управление ----------
  function initState() {
    state = { sel: Object.fromEntries(DIMS.map((d) => [d.key, new Set()])), num: {}, gran: (state && state.gran) || 'day',
      range: (state && state.range) || 90, hex: (state && state.hex) || 'auto', mapColor: (state && state.mapColor) || 'hex', dim: (state && state.dim) || 'rooms', side: (state && state.side) || 'cheap' };
  }
  function seg(id, key, cast = (v) => v) {
    document.querySelectorAll(`#${id} button`).forEach((b) => (b.onclick = () => {
      document.querySelectorAll(`#${id} button`).forEach((x) => x.classList.toggle('on', x === b));
      state[key] = cast(b.dataset.v); update();
    }));
  }
  function setupControls() {
    seg('gran', 'gran'); seg('range', 'range', Number); seg('imbSide', 'side');
    seg('hexSize', 'hex', (v) => (v === 'auto' ? 'auto' : Number(v))); seg('mapColor', 'mapColor');
    const sel = $('#dim');
    sel.innerHTML = DIMS.map((d) => `<option value="${d.key}">${d.name}</option>`).join('');
    sel.value = state.dim; sel.onchange = () => { state.dim = sel.value; update(); };
    $('#themeBtn').onclick = () => {
      const root = document.documentElement;
      const dark = root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
      root.dataset.theme = dark ? 'light' : 'dark'; update();
    };
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', update);
  }

  fetch('data.json', { cache: 'no-cache' }).then((r) => r.json()).then((data) => {
    D = data; prepare(); initState(); buildFilters(); setupControls();
    const g = new Date(D.generated);
    const ts = dayDate[D.tracking_since];
    $('#meta').textContent = `Продажа, Кишинёв мун. · 999.md · обновлено ${g.toLocaleString('ru-RU', { dateStyle: 'medium', timeStyle: 'short' })} · наблюдения с ${ts.toLocaleDateString('ru-RU')}`;
    Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
    update();
  }).catch((e) => { $('#meta').textContent = 'Не удалось загрузить данные: ' + e.message; });
})();
