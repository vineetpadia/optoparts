'use strict';
const $ = (id) => document.getElementById(id);
const esc = (x) =>
  String(x ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const paths = {
  columns: 'M3 4h18v16H3zM9 4v16M15 4v16',
  list: 'M8 5h13M8 12h13M8 19h13M3 5h.8M3 12h.8M3 19h.8',
  bookmark: 'M6 3h12a1 1 0 0 1 1 1v17l-7-4.5L5 21V4a1 1 0 0 1 1-1Z',
  compare: 'M2 5h8v14H2zM14 5h8v14h-8z',
  external: 'M6 18 18 6M6 6h12v12',
  github:
    'M12 1.7a10.5 10.5 0 0 0-3.3 20.5c.5.1.7-.2.7-.5V20c-3 .6-3.6-1.3-3.6-1.3-.5-1.2-1.2-1.5-1.2-1.5-1-.7 0-.6 0-.6 1.1.1 1.7 1.1 1.7 1.1 1 1.6 2.5 1.2 3.1.9.1-.7.4-1.2.7-1.4-2.4-.3-4.9-1.2-4.9-5.3 0-1.2.4-2.1 1.1-2.9-.1-.3-.5-1.4.1-2.9 0 0 .9-.3 3 1.1a10.7 10.7 0 0 1 5.3 0c2-1.4 2.9-1.1 2.9-1.1.6 1.5.2 2.6.1 2.9.7.8 1.1 1.7 1.1 2.9 0 4.1-2.5 5-4.9 5.3.4.3.7 1 .7 2v2.5c0 .3.2.6.8.5A10.5 10.5 0 0 0 12 1.7Z',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM15 15l6 6',
  cube: 'M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5M12 12v10M8 4.5l9 5',
  layers: 'm2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  factory: 'M3 21V5h12v16M8 21v-4h3v4M6 9h1m4 0h1M6 13h1m4 0h1m3-3h6v11H2',
  sliders: 'M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M7 4h4v4H7zM13 10h4v4h-4zM7 16h4v4H7z',
  sort: 'M8 20V4L4 8M8 4l4 4m4-4v16l-4-4m4 4 4-4',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  close: 'M6 6l12 12M18 6 6 18',
  next: 'm9 5 7 7-7 7',
  prev: 'm15 5-7 7 7 7',
  down: 'm5 9 7 7 7-7',
  up: 'm5 15 7-7 7 7',
  spectrum: 'M2 19h4l3-14 4 14h2l2-9 2 9h3',
  link: 'M9 15l6-6M11 6l2-2a5 5 0 0 1 7 7l-2 2m-5 5-2 2a5 5 0 0 1-7-7l2-2',
};
const icon = (key) =>
  `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" stroke-linecap="round" stroke-linejoin="round" ${key === 'github' ? 'fill="currentColor"' : 'stroke="currentColor" stroke-width="1.8" fill="none"'}><path d="${paths[key]}"/></svg>`;
document.querySelectorAll('[data-i]').forEach((el) => (el.innerHTML = icon(el.dataset.i)));
const names = {
  edmund: 'Edmund Optics',
  'suruga-seiki': 'Suruga Seiki',
  'union-optic': 'Union Optic',
  asahi: 'Asahi Spectra',
  omega: 'Omega Optical',
  daheng: 'Daheng Optics',
  chuo: 'THK CHUO',
  linos: 'LINOS',
  rainbow: 'Rainbow Research Optics',
  scientificcomponents: 'Scientific Components',
  thorlabs: 'Thorlabs',
  optosigma: 'OptoSigma',
  eksma: 'EKSMA Optics',
  cvi: 'CVI',
  midopt: 'MidOpt',
  owis: 'OWIS',
  pi: 'PI',
  unice: 'UNICE',
  layertec: 'LAYERTEC',
  lambda: 'Lambda',
  knight: 'Knight Optical',
  'sill-optics': 'Sill Optics',
  'z-optics': 'Z-Optics',
  'ultrafast-innovations': 'Ultrafast Innovations',
};
const human = (key) =>
  key
    .replaceAll('_', ' ')
    .replaceAll('-', ' ')
    .replace(/^./, (s) => s.toUpperCase())
    .replace(/\b(efl|bfl|na|od|sku)\b/gi, (s) => s.toUpperCase())
    .replace(/\bum\b/g, 'µm');
const vendor = (key) => names[key] || human(key);
const categories = {
  lens: 'Lenses',
  filter: 'Filters',
  mirror: 'Mirrors',
  optomechanics: 'Optomechanics',
  beamsplitter: 'Beamsplitters',
  prism: 'Prisms',
  window: 'Windows',
  polarizer: 'Polarizers',
  'catalog-lens': 'Catalog lenses',
  asphere: 'Aspheres',
  'cylindrical-lens': 'Cylindrical lenses',
  'imaging-lens': 'Imaging lenses',
  objective: 'Objectives',
  waveplate: 'Waveplates',
  'catalog-waveplate': 'Catalog waveplates',
  detector: 'Detectors',
  'fiber-collimator': 'Fiber collimators',
  'oap-mirror': 'OAP mirrors',
  grating: 'Gratings',
  'catalog-mirror': 'Catalog mirrors',
};
const category = (k) => categories[k] || human(k);
const label = (p) =>
  ({
    'catalog-lens': 'Catalog lens',
    'catalog-mirror': 'Catalog mirror',
    'oap-mirror': 'OAP mirror',
    'catalog-waveplate': 'Catalog waveplate',
  })[p.category] || human(p.category);
function badge(p) {
  return `<span class="pill">${esc(label(p))}</span>`;
}
const fmt = (n) => n.toLocaleString('en-US');
const money = (p) =>
  p.price == null
    ? 'Spec only'
    : p.price.toLocaleString('en-US', { style: 'currency', currency: p.currency });
const art = (p, record) => {
  const symbol = componentSymbol(record, p);
  if (symbol) return `<div class="thumb part-symbol">${symbol}</div>`;
  return `<div class="thumb" title="Category illustration, not the individual part" aria-hidden="true">${opticArt(p.category, p.subtype)}</div>`;
};
const clean = (s) =>
  String(s)
    .toLowerCase()
    .normalize('NFKC')
    .replace(/[\s,\-_/.:]+/g, ' ')
    .trim();
function readList(key) {
  try {
    const list = JSON.parse(localStorage.getItem('opto.' + key));
    if (Array.isArray(list)) return list;
  } catch {}
  return [];
}
let saved = new Set(readList('saved')),
  compared = new Set(readList('compare').slice(0, 4));
function persist() {
  try {
    localStorage.setItem('opto.saved', JSON.stringify([...saved]));
    localStorage.setItem('opto.compare', JSON.stringify([...compared]));
  } catch {
    notify('Changes are only saved for this session.');
  }
}
function notify(message) {
  clearTimeout(noticeId);
  $('notice').textContent = message;
  $('notice').hidden = false;
  noticeId = setTimeout(() => ($('notice').hidden = true), 3000);
}
function compareBox(p) {
  return `<input type="checkbox" data-compare="${esc(p.id)}" aria-label="Compare ${esc(p.id)}" title="Add to comparison" ${compared.has(p.id) ? 'checked' : ''}>`;
}
function saveButton(p) {
  const on = saved.has(p.id);
  return `<button class="save ${on ? 'active' : ''}" aria-pressed="${on}" title="${on ? 'Remove from saved' : 'Save part'}" aria-label="Save ${esc(p.id)}" data-save="${esc(p.id)}">${icon('bookmark')}</button>`;
}
