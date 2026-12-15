'use strict';
const panel = $('panel'),
  detailCache = new Map();
async function json(path) {
  const res = await fetch(path);
  if (!res.ok) throw Error(`${path}: ${res.status}`);
  return res.json();
}
async function readPart(p) {
  if (!detailCache.has(p.chunk)) {
    if (detailCache.size >= 8) detailCache.delete(detailCache.keys().next().value);
    detailCache.set(
      p.chunk,
      json(p.chunk).catch((e) => {
        detailCache.delete(p.chunk);
        throw e;
      }),
    );
  }
  const raw = (await detailCache.get(p.chunk))[p.id];
  if (!raw) throw Error('Catalog changed; refresh this page.');
  return raw;
}
function link(url, text) {
  return /^https?:\/\//i.test(url)
    ? `<a href="${esc(url)}" rel="noopener" target="_blank">${esc(text)} ↗</a>`
    : esc(text);
}
function properties(p, d) {
  const s = d.lens || d.mirror || d.component || d.waveplate || {};
  const info = {
    category: label(p),
    type: p.subtype,
    material: p.material,
    mount: p.mount,
    ...p.specs,
    ...s,
    ...s.attributes,
  };
  for (const key of ['subtype', 'attributes', 'surfaces', 'materials', 'lens_type', 'shape'])
    delete info[key];
  if (d.coating?.kind) info.coating = d.coating.kind;
  if (p.bands?.length)
    info.listed_bands_nm = [...new Set(p.bands.map(([a, b]) => (a === b ? a : `${a}–${b}`)))].join(', ');
  return Object.fromEntries(
    Object.entries(info)
      .filter(([, v]) => v != null && v !== '')
      .map(([k, v]) => [
        k,
        Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : String(v),
      ]),
  );
}
function specsTable(info) {
  return `<table class="specTable"><tbody>${Object.entries(info)
    .map(([k, v]) => `<tr><th>${esc(human(k))}</th><td>${esc(v)}</td></tr>`)
    .join('')}</tbody></table>`;
}
function chart(curve) {
  const samples = curve.samples,
    first = samples[0][0],
    last = samples.at(-1)[0];
  const points = samples
    .map(
      ([x, y]) =>
        `${(36 + (404 * (x - first)) / (last - first || 1)).toFixed(2)},${(158 - y * 1.38).toFixed(2)}`,
    )
    .join(' ');
  const levels = [0, 25, 50, 75, 100]
    .map(
      (y) =>
        `<path d="M36 ${158 - y * 1.38}h404" stroke="#e2e9f3"/><text x="30" text-anchor="end" y="${162 - y * 1.38}">${y}%</text>`,
    )
    .join('');
  const kind =
    curve.kind === 'vendor_reference_curve'
      ? 'Vendor reference curve'
      : 'Digitized catalog plot · approximate';
  return `<h3>Transmission</h3><small>${kind} · ${fmt(samples.length)} samples</small>
    <svg class="graph" viewBox="0 0 472 188" font-size="11" fill="#64748b" role="img" aria-label="Transmission versus wavelength from ${first} to ${last} nm">${levels}<polyline points="${points}" fill="none" stroke="#1565e6" stroke-width="1.7"/><text x="36" y="177">${first} nm</text><text x="440" y="177" text-anchor="end">${last} nm</text></svg>
    <button class="link" data-samples>${icon('download')} Download samples</button><small>${esc((curve.warnings || []).join(' '))}</small>`;
}
function showPanel(title, contents, drawer = false) {
  panel.className = drawer ? 'drawer' : '';
  panel.innerHTML = `<div class="modalbar"><h2>${title}</h2>${drawer ? `<button class="secondary" data-copy>${icon('link')} Copy link</button>` : ''}<button class="square" aria-label="Close" data-close>${icon('close')}</button></div><div class="inside">${contents}</div>`;
  if (!panel.open) panel.showModal();
  panel.scrollTop = 0;
  panel.querySelector('[data-close]').focus();
}
async function detail(id) {
  const p = byId.get(id);
  if (!p) return;
  opened = id;
  url();
  showPanel(
    'Part details',
    `<div class="product"><div class="thumb part-symbol"></div><div>${badge(p)}<h2>${esc(p.sku)}</h2>${esc(vendor(p.vendor))}</div></div><p>${esc(p.title || p.sku)}</p><div class="actions">${saveButton(p)}${p.links ? `<button class="primary" data-mount="${esc(p.id)}">${icon('link')} Mounting links (${fmt(p.links)})</button>` : ''}<button class="secondary" data-toggle="${esc(id)}">${icon('compare')} ${compared.has(id) ? 'Remove from compare' : 'Add to compare'}</button></div><div id="details">Loading specifications…</div>`,
    true,
  );
  const details = $('details');
  try {
    const d = await readPart(p);
    if (opened !== id || !details.isConnected) return;
    panel.querySelector('.product .thumb').outerHTML = art(p, d);
    const thumb = panel.querySelector('.product .thumb');
    const save = document.createElement('button');
    save.className = 'link';
    save.dataset.svg = '';
    save.title = thumb.classList.contains('part-symbol')
      ? 'Download vector symbol (SVG)'
      : 'Download generic category illustration (SVG)';
    save.setAttribute('aria-label', save.title);
    save.innerHTML = `${icon('download')} SVG`;
    save.onclick = () => downloadSvg(thumb, p.id);
    panel.querySelector('.product').append(save);
    const sources = (d.sources || [])
      .map(
        (s) =>
          `<p>${link(s.url, human(s.kind))}<small>${esc(s.note)} ${s.retrieved_at ? '· Retrieved ' + esc(s.retrieved_at.slice(0, 10)) : ''}</small></p>`,
      )
      .join('');
    const offer =
      p.price == null
        ? '<strong>Specification only</strong><small>No price or availability recorded.</small>'
        : `<strong>${money(p)} ${esc(p.currency)}</strong> · ${link(d.offer?.url, 'Supplier listing')}<small>Price snapshot: ${esc(p.date)} · ${p.stock == null ? 'Stock unknown' : p.stock ? 'In stock when retrieved' : 'Out of stock when retrieved'}. Verify with the supplier.</small>`;
    const surfaces = d.lens?.surfaces
      ?.map(
        (s, i) =>
          `<tr><th>${i + 1}</th><td>${s.radius_mm ?? 'Flat'}</td><td>${s.thickness_mm ?? '—'}</td><td>${esc(s.material)}</td></tr>`,
      )
      .join('');
    const { spectrum, ...record } = d;
    details.innerHTML =
      `${offer}${spectrum ? chart(spectrum) : ''}<h3>Specifications</h3>${specsTable(properties(p, d))}${surfaces ? `<h3>Lens prescription</h3><table class="specTable"><thead><tr><td>#</td><td>Radius (mm)</td><td>Thickness (mm)</td><td>Medium</td></tr></thead><tbody>${surfaces}</tbody></table>` : ''}<h3>Sources</h3>${sources || 'Not listed'}<details><summary>Catalog record</summary><pre>${esc(JSON.stringify(record, null, 2))}</pre></details>`;
  } catch {
    if (opened !== id || !details.isConnected) return;
    panel.querySelector('.product .thumb').outerHTML = art(p);
    details.textContent = 'Unable to load this record. Refresh to retry.';
  }
}
async function comparison() {
  opened = null;
  url();
  const ids = [...compared];
  if (!ids.length) {
    showPanel(
      'Compare parts',
      '<p>Tick the box next to each component to compare up to four parts side by side.</p><button class="primary" data-close>Browse parts</button>',
    );
    return;
  }
  showPanel('Compare parts', 'Loading specifications…');
  const rows = ids.map((id) => byId.get(id));
  try {
    const raw = await Promise.all(rows.map(readPart));
    if (opened || !panel.open || JSON.stringify(ids) !== JSON.stringify([...compared])) return;
    const data = rows.map((p, i) => ({
      supplier: vendor(p.vendor),
      price: money(p),
      snapshot: p.date,
      ...properties(p, raw[i]),
    }));
    const keys = [...new Set(data.flatMap((x) => Object.keys(x)))];
    showPanel(
      `Compare parts (${ids.length}/4)`,
      `<div class="actions"><button class="secondary" data-close>Add more parts</button><button class="secondary" data-csv>Export CSV</button><button class="link" data-empty>Clear all</button></div>
      <div class="compareWrap"><table class="specTable comparison"><thead><tr><th>Component</th>${rows.map((p, i) => `<td>${art(p, raw[i])}<button class="part" data-part="${esc(p.id)}">${esc(p.sku)}</button><button class="link" data-remove="${esc(p.id)}">Remove</button></td>`).join('')}</tr></thead><tbody>${keys.map((k) => `<tr class="${new Set(data.map((d) => d[k])).size > 1 ? 'different' : ''}"><th>${esc(human(k))}</th>${data.map((d) => `<td>${esc(d[k] ?? '—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div><p>Shaded rows differ. Missing data is not a match. Always check mechanical fit and current pricing.</p>`,
    );
    panel.querySelector('[data-csv]').onclick = () =>
      csv('comparison', [['field', ...ids], ...keys.map((k) => [k, ...data.map((d) => d[k])])]);
  } catch {
    if (panel.open && !opened) showPanel('Compare parts', 'Unable to load these records. Please retry.');
  }
}
// Keep gradients, paths and labels editable. Export only the isolated thumbnail,
// never the drawer, unrelated page markup or a rasterized browser screenshot.
function downloadSvg(thumb, id) {
  const svg = thumb.querySelector('svg').cloneNode(true);
  const artType = thumb.classList.contains('part-symbol') ? 'symbol' : 'illustration';
  svg.removeAttribute('aria-hidden');
  const box = svg.viewBox.baseVal;
  svg.setAttribute('width', box.width * 4);
  svg.setAttribute('height', box.height * 4);
  const title = svg.querySelector('title') || document.createElementNS(svg.namespaceURI, 'title');
  title.textContent = id + ' · ' + (title.textContent || 'Generic category illustration');
  svg.prepend(title);
  const source = new XMLSerializer().serializeToString(svg);
  const file = new Blob([source], { type: 'image/svg+xml;charset=utf-8' });
  downloadFile(file, `optoparts-${id.replace(/[^a-zA-Z0-9_.-]/g, '_')}-${artType}.svg`);
}
function csv(name, rows) {
  function quote(v) {
    let text = String(v ?? '');
    if (typeof v === 'string' && /^\s*[=+@-]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  }
  const file = new Blob(['\ufeff', ...rows.map((row) => row.map(quote).join(',') + '\r\n')], {
    type: 'text/csv;charset=utf-8',
  });
  downloadFile(file, 'optoparts-' + name + '.csv');
}
function downloadFile(file, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(file);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function selectCompare(id) {
  if (compared.has(id)) compared.delete(id);
  else if (compared.size === 4) {
    if (panel.open) panel.querySelector('[data-toggle]').textContent = 'Limit: four parts';
    else notify('Compare up to four parts. Remove one to add another.');
    return false;
  } else compared.add(id);
  persist();
  buttons();
  document.querySelectorAll('[data-compare]').forEach((el) => {
    el.checked = compared.has(el.dataset.compare);
    el.closest('tr').classList.toggle('selected', el.checked);
  });
  return true;
}
