'use strict';
// Facets are ANDed, checked choices within one facet are ORed. Numeric bounds are inclusive.
let meta,
  parts = [],
  byId,
  hits = [],
  cat = '',
  savedOnly = false,
  opened = null,
  noticeId,
  debounce,
  current = 1;
let columns = [],
  bins = [],
  fields = {},
  order = '',
  direction = 1,
  customColumns = false;
const checks = ['priced', 'stock', 'curve', 'linked'];
const titles = {
  vendor: 'Supplier',
  subtype: 'Type',
  category: 'Category',
  material: 'Material',
  coating: 'Coating',
  mount: 'Mount',
  bands: 'Wavelength (nm)',
  diameter_mm: 'Diameter (mm)',
  efl_mm: 'EFL (mm)',
  bfl_mm: 'BFL (mm)',
  center_wavelength_nm: 'CWL (nm)',
  bandwidth_nm: 'Bandwidth (nm)',
  numerical_aperture: 'NA',
  magnification_x: 'Magnification (×)',
  working_distance_mm: 'Working dist. (mm)',
  clear_aperture_mm: 'Clear aperture (mm)',
  roc_mm: 'ROC (mm)',
  grooves_per_mm: 'Grooves/mm',
  blaze_wavelength_nm: 'Blaze λ (nm)',
  design_wavelength_nm: 'Design λ (nm)',
  price: 'Unit price',
  stock: 'Stock¹',
  date: 'Price date',
  curve: 'Spectrum',
  title: 'Description',
  sku: 'Part number',
};
const textKeys = ['vendor', 'subtype', 'material', 'mount', 'coating'];
const groups = {
  'Lenses & imaging': ['lens', 'asphere', 'cylindrical-lens', 'imaging-lens', 'objective', 'catalog-lens'],
  'Optical components': [
    'filter',
    'mirror',
    'beamsplitter',
    'prism',
    'window',
    'grating',
    'oap-mirror',
    'catalog-mirror',
  ],
  Polarization: ['polarizer', 'waveplate', 'catalog-waveplate'],
  'Hardware & detection': ['optomechanics', 'fiber-collimator', 'detector'],
};
const fieldsByCat = {
  lens: 'diameter_mm efl_mm material bands bfl_mm clear_aperture_mm',
  asphere: 'diameter_mm efl_mm numerical_aperture bands bfl_mm',
  'cylindrical-lens': 'efl_mm width_mm height_mm material bands coating',
  'catalog-lens': 'efl_mm diameter_mm material coating design_wavelength_nm bands',
  'catalog-mirror': 'diameter_mm thickness_mm bands coating material width_mm',
  'catalog-waveplate': 'diameter_mm clear_aperture_mm thickness_mm material',
  'imaging-lens': 'mount efl_mm magnification_x working_distance_mm max_sensor_size_mm',
  objective: 'magnification_x numerical_aperture working_distance_mm efl_mm bands',
  filter: 'center_wavelength_nm bandwidth_nm diameter_mm cut_wavelength_nm optical_density bands',
  mirror: 'diameter_mm bands coating roc_mm material',
  beamsplitter: 'bands width_mm diameter_mm material coating',
  prism: 'material leg_mm width_mm bands deviation_deg',
  window: 'material diameter_mm thickness_mm bands coating',
  grating: 'grooves_per_mm blaze_wavelength_nm blaze_angle_deg width_mm height_mm bands',
  'oap-mirror': 'diameter_mm efl_mm off_axis_angle_deg parent_focal_length_mm coating',
  polarizer: 'diameter_mm bands material clear_aperture_mm',
  waveplate: 'design_wavelength_nm diameter_mm material clear_aperture_mm bands',
  optomechanics: 'travel_mm optic_diameter_mm post_diameter_mm diameter_mm length_mm width_mm',
  'fiber-collimator': 'efl_mm material model_primary_wavelength_nm model_entrance_pupil_mm bands',
  detector: 'material bands photosensitive_diameter_mm effective_pixels_horizontal effective_pixels_vertical',
  '': 'material diameter_mm efl_mm bands',
};
function defaultFields() {
  return fieldsByCat[cat].split(' ');
}
function defaults() {
  const specs = defaultFields();
  columns = [
    'vendor',
    ...(!cat ? ['category'] : []),
    'subtype',
    ...(cat ? specs : ['diameter_mm', 'efl_mm', 'bands', 'material']),
    'price',
    'stock',
  ];
  if (matchMedia('(max-width:690px)').matches)
    columns = [
      'subtype',
      specs[cat ? 0 : 1],
      'price',
      ...columns.filter((k) => !['subtype', specs[cat ? 0 : 1], 'price'].includes(k)),
    ];
  bins = ['vendor', 'subtype', ...specs.slice(0, 4)].map(bin);
  order = '';
  direction = 1;
  customColumns = false;
}
function bin(key) {
  return { key, min: '', max: '', choices: new Set(), query: '' };
}
const numeric = (k) => Object.hasOwn(meta.fields, k);
const title = (k) => titles[k] || human(k).replace(/ (mm|nm|µm|deg)$/, ' ($1)');
const fieldLabel = (key, v) => (key === 'vendor' ? vendor(v) : key === 'subtype' ? human(v) : String(v));
const values = (p, k) => (numeric(k) ? p.specs?.[k] : p[k]);
const size = () => Number($('pageSize').value);
const selected = (b) => b.choices.size || b.min !== '' || b.max !== '';
const wavelength = (p, w) =>
  p.bands?.some(([a, b]) => w >= a && w <= b) ||
  p.specs?.center_wavelength_nm === w ||
  p.specs?.design_wavelength_nm === w;
function accepts(p, b) {
  if (b.key === 'bands')
    return (
      (!b.min || wavelength(p, +b.min)) && (!b.choices.size || [...b.choices].some((w) => wavelength(p, +w)))
    );
  const v = values(p, b.key);
  return (
    v != null &&
    (!b.choices.size || b.choices.has(String(v))) &&
    (!b.min || +v >= +b.min) &&
    (!b.max || +v <= +b.max)
  );
}
function buttons() {
  $('savedN').textContent = saved.size;
  $('compareN').textContent = compared.size;
  $('compare').classList.toggle('ready', !!compared.size);
  $('saved').classList.toggle('active', savedOnly);
  $('saved').setAttribute('aria-pressed', savedOnly);
  $('explore').classList.toggle('active', !savedOnly && !cat);
  document.querySelectorAll('[data-cat]').forEach((b) => b.classList.toggle('active', b.dataset.cat === cat));
}
function categoryIcon(key) {
  const paths = {
    lens: 'M12 2Q2 12 12 22Q22 12 12 2Z',
    asphere: 'M16 2Q8 3 8 12Q8 21 16 22Z',
    'cylindrical-lens': 'M3 18V9Q6 2 12 9v9zM3 9l9-5q5-2 9 1v8l-9 5M12 9l9-4',
    'imaging-lens': 'M4 6h4v12H4zM8 5h9v14H8zM17 8h4v8h-4M11 5v14m3-14v14',
    objective: 'M6 3h12v10l-4 6h-4l-4-6zM6 7h12M6 12h12M10 19v2h4v-2',
    mirror: 'M7 20 16 3l3 2-9 17zM7 16l-3-1m6-4-3-1m6-4-3-1',
    filter: 'M17 4A8 10 35 1 0 11 21A8 10 35 0 0 17 4ZM8 19 18 6',
    beamsplitter: pathsForCube(),
    prism: 'M2 19 10 5l8 14zm8-14 5-2 7 13-4 3',
    window: 'M3 9 16 3l5 12-13 6zM5 9l4 10',
    grating: 'M3 6h18v13H3zM6 6v13M9 6v13m3 0V6m3 0v13m3 0V6',
    'oap-mirror': 'M3 4q4 14 18 15v-3Q10 15 6 4z',
    polarizer: 'M12 3a9 9 0 1 1 0 18 9 9 0 1 1 0-18Zm0 1v16M8 5v14m8-14v14',
    waveplate: 'M12 3a9 9 0 1 1 0 18 9 9 0 1 1 0-18Zm-5 14L17 7m-5 0h5v5',
    optomechanics: 'M3 4h18v4H3zm2 4v4h14V8M3 12h18v5H3zm-1 5v3h20v-3M7 6h1m8 0h1',
    detector:
      'M5 5h14v14H5zM9 9h6v6H9zM8 2v3m4-3v3m4-3v3M8 19v3m4-3v3m4-3v3M2 8h3m-3 4h3m-3 4h3M19 8h3m-3 4h3m-3 4h3',
    'fiber-collimator': 'M2 12h6m0-4h9v8H8zm9-2h4v12h-4M10 8v8',
  };
  function pathsForCube() {
    return 'M3 6l12-3 6 5v12H9l-6-4zm0 0 6 3h12M9 9v11L21 8';
  }
  return `<i class="symbol"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[key.replace('catalog-', '')]}" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" fill="none"/></svg></i>`;
}
function index() {
  $('cats').innerHTML = Object.entries(groups)
    .map(
      ([group, keys]) =>
        `<div class="group">${group}</div>` +
        keys
          .filter((k) => meta.categories[k])
          .map(
            (k) =>
              `<button data-cat="${k}">${categoryIcon(k)}${category(k)}<small>${fmt(meta.categories[k])}</small></button>`,
          )
          .join(''),
    )
    .join('');
  $('count').textContent = fmt(meta.count);
  $('totals').textContent =
    `${Object.keys(meta.vendors).length} suppliers · ${Object.keys(meta.categories).length} categories`;
}
function buildBins() {
  $('bins').innerHTML = bins
    .map((b, i) => {
      const key = b.key,
        options = Object.keys(fields).filter((k) => k === key || !bins.some((other) => other.key === k));
      const input =
        key === 'bands'
          ? `<input data-min type="number" min="0" step="any" aria-label="Wavelength in nm" placeholder="e.g. 532 nm" value="${esc(b.min)}">`
          : numeric(key)
            ? `<input type="number" step="any" data-min placeholder="Min" aria-label="Minimum ${title(key)}" value="${esc(b.min)}">–<input type="number" step="any" data-max placeholder="Max" aria-label="Maximum ${title(key)}" value="${esc(b.max)}">`
            : `<input data-find type="search" placeholder="Filter ${title(key).toLowerCase()}…" aria-label="Find ${title(key)}" value="${esc(b.query)}">`;
      return `<section class="bin" data-index="${i}" data-field="${key}"><div class="binname"><select title="${esc(fields[key])}" aria-label="Parameter ${i + 1}">${options.map((k) => `<option value="${k}" ${k === key ? 'selected' : ''}>${title(k)}</option>`).join('')}</select><button data-delete aria-label="Remove ${title(key)} filter">${icon('close')}</button></div><div class="range">${input}</div><div class="optionlist"></div></section>`;
    })
    .join('');
}
const lines = [
  355, 405, 450, 488, 515, 532, 561, 594, 633, 635, 660, 780, 785, 808, 850, 980, 1030, 1064, 1310, 1550,
];
function options(b, el, resetScroll = false) {
  const scroll = el.scrollTop;
  const entries = [...b.counts.keys()];
  for (const v of b.choices) if (!b.counts.has(v)) entries.push(v);
  const query = clean(b.query),
    text = (v) => fieldLabel(b.key, v);
  const list = entries.filter(
    (v) =>
      (!query || clean(text(v)).includes(query)) &&
      (!numeric(b.key) || ((!b.min || +v >= +b.min) && (!b.max || +v <= +b.max))),
  );
  if (numeric(b.key) && !b.min && !b.max)
    list.sort((x, y) => (b.counts.get(y) || 0) - (b.counts.get(x) || 0) || +x - +y);
  else if (numeric(b.key) || b.key === 'bands') list.sort((a, b) => Number(a) - Number(b));
  else list.sort((a, v) => (b.counts.get(v) || 0) - (b.counts.get(a) || 0) || text(a).localeCompare(text(v)));
  // Keep selected values visible even for properties with thousands of distinct values.
  const shown = list.slice(0, b.showAll ? list.length : 150);
  for (const v of b.choices) if (!shown.includes(v)) shown.unshift(v);
  el.innerHTML =
    shown
      .map(
        (v) =>
          `<label title="${esc(text(v))}"><input type="checkbox" value="${esc(v)}" ${b.choices.has(v) ? 'checked' : ''}><span>${esc(text(v))}</span><small>${fmt(b.counts.get(v) || 0)}</small></label>`,
      )
      .join('') +
      (list.length > 150 && !b.showAll
        ? `<button class="link" data-more>Show all ${fmt(list.length)} values</button>`
        : '') || '<p>No listed values</p>';
  if (!resetScroll) el.scrollTop = scroll;
}
function url() {
  const p = new URLSearchParams();
  if (cat) p.set('category', cat);
  if (savedOnly) p.set('saved', 1);
  if ($('query').value) p.set('q', $('query').value);
  for (const k of checks) if ($(k).checked) p.set(k, 1);
  if ($('maxPrice').value) {
    p.set('max', $('maxPrice').value);
    p.set('currency', $('currency').value);
  }
  if (order) p.set('sort', (direction < 0 ? '-' : '') + order);
  if (customColumns) p.set('columns', columns.join(','));
  if (current > 1) p.set('page', current);
  if (size() !== 50) p.set('rows', size());
  const normal = ['vendor', 'subtype', ...defaultFields().slice(0, 4)];
  if (bins.map((b) => b.key).join() !== normal.join()) p.set('params', bins.map((b) => b.key).join());
  for (const b of bins) {
    if (b.min) p.set(b.key + '.min', b.min);
    if (b.max) p.set(b.key + '.max', b.max);
    for (const v of b.choices) p.append(b.key, v);
  }
  if (opened) p.set('part', opened);
  for (const id of mounts.active()) p.append('chain', id);
  history.replaceState(null, '', location.pathname + (p.size ? '?' + p : ''));
}
function restore() {
  const p = new URLSearchParams(location.search);
  cat = Object.hasOwn(meta.categories, p.get('category')) ? p.get('category') : '';
  savedOnly = p.has('saved');
  defaults();
  $('query').value = p.get('q') || '';
  $('maxPrice').value = p.get('max') || '';
  $('currency').value = p.get('currency') === 'EUR' ? 'EUR' : 'USD';
  for (const key of checks) $(key).checked = p.has(key);
  current = Math.max(1, parseInt(p.get('page')) || 1);
  $('pageSize').value = ['25', '100'].includes(p.get('rows')) ? p.get('rows') : '50';
  if (p.has('params'))
    bins = [...new Set(p.get('params').split(','))].filter((k) => Object.hasOwn(fields, k)).map(bin);
  for (const b of bins) {
    b.choices = new Set(p.getAll(b.key));
    for (const k of ['min', 'max']) {
      const v = p.get(b.key + '.' + k);
      if (v && Number.isFinite(+v)) b[k] = String(+v);
    }
  }
  if (p.has('columns')) {
    customColumns = true;
    columns = [...new Set(p.get('columns').split(','))].filter((k) => available.has(k) && k !== 'sku');
  }
  const sort = p.get('sort') || '';
  direction = sort.startsWith('-') ? -1 : 1;
  order = sort.replace(/^-/, '');
  if (![...columns, 'sku'].includes(order)) order = '';
  buildBins();
  search(false);
  mounts.init();
  $('openBench').disabled = false;
  $('openBench').onclick = () => bench.open();
  if (p.has('bench')) bench.open([], p.get('bench'));
  else if (p.has('chain')) mounts.open(p.getAll('chain'));
  else if (byId.has(p.get('part'))) detail(p.get('part'));
}
function reset(newCat = cat) {
  cat = newCat;
  defaults();
  $('query').value = $('maxPrice').value = '';
  $('currency').value = 'USD';
  for (const key of checks) $(key).checked = false;
  buildBins();
  search();
  $('items').scrollLeft = 0;
  $('bins').scrollLeft = 0;
}
function search(first = true) {
  clearTimeout(debounce);
  if (first) current = 1;
  const raw = $('query').value.toLowerCase().trim(),
    query = clean(raw),
    words = query.split(/\s+/).filter(Boolean);
  const max = $('maxPrice').value,
    ccy = $('currency').value,
    priced = $('priced').checked,
    stock = $('stock').checked,
    curve = $('curve').checked,
    linked = $('linked').checked;
  for (const b of bins) b.counts = new Map();
  const active = bins.filter(selected);
  hits = [];
  // Counts in each menu respect all the OTHER menus (disjunctive faceting).
  outer: for (const p of parts) {
    if (
      (cat && p.category !== cat) ||
      (savedOnly && !saved.has(p.id)) ||
      (priced && p.price == null) ||
      (stock && !p.stock) ||
      (linked && !p.links) ||
      (curve && !p.curve)
    )
      continue;
    if (max && (p.currency !== ccy || p.price == null || p.price > +max)) continue;
    if (query) {
      if (!words.every((w) => p.text.includes(w))) continue;
      p.rank =
        p.sku.toLowerCase() === raw || p.id.toLowerCase() === raw
          ? 0
          : p.sku.toLowerCase().startsWith(raw)
            ? 1
            : p.text.includes(query)
              ? 2
              : 3;
    }
    let failed = null;
    for (const b of active)
      if (!accepts(p, b)) {
        if (failed) continue outer;
        failed = b;
      }
    if (!failed) hits.push(p);
    for (const b of failed ? [failed] : bins) {
      const add = (v) => {
        const s = String(v);
        b.counts.set(s, (b.counts.get(s) || 0) + 1);
      };
      if (b.key === 'bands') {
        for (const n of p.lines) add(n);
      } else {
        const v = values(p, b.key);
        if (v != null) add(v);
      }
    }
  }
  document.querySelectorAll('.optionlist').forEach((el, i) => options(bins[i], el));
  const chips = [];
  function chip(k, text, v = '') {
    chips.push(`<button data-clear="${k}" data-value="${esc(v)}">${esc(text)} ${icon('close')}</button>`);
  }
  for (const b of bins) {
    if (b.min || b.max)
      chip(b.key, b.key === 'bands' ? b.min + ' nm' : `${title(b.key)}: ${b.min || '…'} – ${b.max || '…'}`);
    for (const v of b.choices) chip(b.key, `${title(b.key)}: ${fieldLabel(b.key, v)}`, v);
  }
  if (max) chip('maxPrice', `≤ ${max} ${ccy}`);
  if (curve) chip('curve', 'With spectrum');
  if (linked) chip('linked', 'Mounting links');
  if (stock) chip('stock', 'In stock at retrieval');
  if (priced) chip('priced', 'With price');
  $('chips').innerHTML = chips.join('');
  $('heading').textContent = savedOnly ? 'Saved parts' : cat ? category(cat) : 'All components';
  $('found').textContent = `${fmt(hits.length)} ${hits.length === 1 ? 'result' : 'results'}`;
  $('download').disabled = !hits.length;
  if (!customColumns) for (const { key } of active) if (!columns.includes(key)) columns.splice(2, 0, key);
  if (order) hits.sort(compareRows);
  else if (query) hits.sort((a, b) => a.rank - b.rank);
  render();
}
function value(p, key) {
  if (key === 'vendor') return vendor(p.vendor);
  if (key === 'category') return label(p);
  if (key === 'subtype') return p.subtype && human(p.subtype);
  if (key === 'bands')
    return p.bands?.length
      ? [...new Set(p.bands.map(([a, b]) => (a === b ? String(a) : a + '–' + b)))].join(', ')
      : null;
  if (key === 'stock') return p.stock == null ? null : p.stock ? 'Yes' : 'No';
  if (key === 'curve') return p.curve ? 'Yes' : 'No';
  return values(p, key);
}
const collator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' });
function compareRows(a, b) {
  const va = order === 'bands' ? a.bands?.[0][0] : value(a, order),
    vb = order === 'bands' ? b.bands?.[0][0] : value(b, order);
  if (va == null || vb == null) return Number(va == null) - Number(vb == null);
  if (order === 'price' && a.currency !== b.currency) return a.currency.localeCompare(b.currency);
  return direction * (typeof va === 'number' ? va - vb : collator.compare(va, vb));
}
function cell(p, k) {
  const v = value(p, k),
    num = k === 'price' || numeric(k);
  if (v == null) return `<td class="dim ${num ? 'num' : ''}">—</td>`;
  const val = k === 'price' ? money(p) : String(v);
  const stamp = k === 'price' || k === 'stock';
  const hint = stamp ? `Snapshot: ${p.date}${k === 'price' ? ' ' + p.currency : ''}` : val;
  const cls = k === 'stock' ? (p.stock ? 'stocked' : 'unavailable') : k;
  return `<td class="${num ? 'num ' : ''}${cls}" title="${esc(hint)}"><span class="clip">${esc(val)}</span></td>`;
}
function header(k) {
  const hint =
    fields[k] ||
    (k === 'price'
      ? 'Snapshot prices grouped by currency'
      : k === 'stock'
        ? 'Availability at retrieval, not live stock'
        : title(k));
  return `<th scope="col" class="${k === 'sku' ? 'pin ' : ''}${order === k ? 'sorted' : ''}" aria-sort="${order !== k ? 'none' : direction === 1 ? 'ascending' : 'descending'}"><button title="${esc(hint)}" data-sort="${k}">${esc(title(k))}<span class="arrow">${order === k ? (direction === 1 ? '▲' : '▼') : '↕'}</span></button></th>`;
}
function row(p) {
  return `<tr data-row="${esc(p.id)}" class="${compared.has(p.id) ? 'selected' : ''}"><td class="pin">${compareBox(p)}</td><td class="pin"><div class="partBox"><button class="part" data-part="${esc(p.id)}" title="${esc(p.title || p.id)}">${esc(p.sku)}</button>${p.links ? `<button data-mount="${esc(p.id)}" class="chainIcon" aria-label="Mounting links for ${esc(p.sku)}" title="Explore ${fmt(p.links)} mounting links, including partial matches">${icon('link')}</button>` : ''}${p.curve ? `<span class="curveIcon" title="Transmission spectrum">${icon('spectrum')}</span>` : ''}</div></td>${columns.map((k) => cell(p, k)).join('')}<td class="saveCell">${saveButton(p)}</td></tr>`;
}
function render() {
  const count = Math.max(1, Math.ceil(hits.length / size()));
  current = Math.min(count, Math.max(1, current));
  const start = (current - 1) * size(),
    end = Math.min(start + size(), hits.length);
  const empty = savedOnly && !saved.size;
  $('items').innerHTML = hits.length
    ? `<table class="parts"><thead><tr><th class="pin" title="Select up to four to compare">${icon('compare')}</th>${['sku', ...columns].map(header).join('')}<th title="Save in this browser">${icon('bookmark')}</th></tr></thead><tbody>${hits.slice(start, end).map(row).join('')}</tbody></table>`
    : `<div class="empty"><h2>${empty ? 'No saved parts yet' : 'No matching parts'}</h2><p>${empty ? 'Bookmark a part to save it on this device.' : 'Missing values are excluded when you filter by a parameter.'}</p><button class="primary" data-restart>${empty ? 'Browse catalog' : 'Clear search and filters'}</button></div>`;
  $('items').scrollTop = 0;
  $('pages').innerHTML = hits.length
    ? `<span>${fmt(start + 1)}–${fmt(end)} of ${fmt(hits.length)}</span><div class="pager"><button aria-label="Previous page" data-page="${current - 1}" ${current === 1 ? 'disabled' : ''}>${icon('prev')}</button><input id="jump" aria-label="Page number" type="number" min="1" max="${count}" value="${current}"><span>/ ${fmt(count)}</span><button aria-label="Next page" data-page="${current + 1}" ${current === count ? 'disabled' : ''}>${icon('next')}</button></div>`
    : '';
  buttons();
  url();
}
