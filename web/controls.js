'use strict';
function choose(mode) {
  const isColumns = mode === 'columns',
    keys = isColumns
      ? ['vendor', 'category', 'subtype', 'title', 'price', 'date', 'stock', 'curve', ...Object.keys(fields)]
      : Object.keys(fields);
  const currentKeys = isColumns ? columns : bins.map((b) => b.key);
  const rest = [...new Set(keys)]
    .filter((k) => !currentKeys.includes(k) && available.has(k))
    .sort((a, b) => title(a).localeCompare(title(b)));
  const choices = (list) =>
    list
      .map(
        (k) =>
          `<label title="${esc(fields[k] || title(k))}"><input type="checkbox" ${currentKeys.includes(k) ? 'checked' : ''} value="${k}">${title(k)}</label>`,
      )
      .join('');
  showPanel(
    isColumns ? 'Table columns' : 'Parametric filters',
    `<div class="choose"><h3>Displayed</h3>${choices(currentKeys)}<h3>Available fields</h3>${choices(rest)}</div><div class="actionFoot"><button data-close class="secondary">Cancel</button><button id="useFields" class="primary">Apply</button></div>`,
  );
  $('useFields').onclick = () => {
    const selectedKeys = [...panel.querySelectorAll('input:checked')].map((node) => node.value);
    if (isColumns) {
      customColumns = true;
      columns = selectedKeys;
      if (!columns.includes(order) && order !== 'sku') order = '';
    } else {
      bins = selectedKeys.map((k) => bins.find((b) => b.key === k) || bin(k));
      buildBins();
      $('bins').scrollLeft = $('bins').scrollWidth;
    }
    panel.close();
    search(!isColumns);
  };
}
function filterPanel(on) {
  document.body.classList.toggle('filtering', on);
  $('shade').hidden = !on;
  if (on) $('hideFilters').focus();
}
function wire() {
  $('lookup').onsubmit = (e) => {
    e.preventDefault();
    search();
  };
  const delayed = () => {
    clearTimeout(debounce);
    debounce = setTimeout(search, 180);
  };
  $('query').oninput = delayed;
  $('maxPrice').oninput = delayed;
  [...checks, 'currency'].forEach((k) => ($(k).onchange = () => search()));
  $('reset').onclick = () => reset();
  $('columns').onclick = () => choose('columns');
  $('addSpec').onclick = () => choose('params');
  $('toggleFilters').onclick = () => {
    const hidden = ($('filterPanel').hidden = !$('filterPanel').hidden);
    $('toggleFilters').setAttribute('aria-expanded', !hidden);
    $('toggleFilters').querySelector('span').textContent = hidden ? 'Show filters' : 'Hide filters';
  };
  $('bins').oninput = (e) => {
    const el = e.target,
      group = el.closest('.bin'),
      b = bins[+group.dataset.index];
    if (el.matches('[data-find]')) {
      b.query = el.value;
      options(b, group.querySelector('.optionlist'), true);
    }
    if (el.type === 'number') {
      b[el.hasAttribute('data-min') ? 'min' : 'max'] = el.value;
      if (b.key === 'bands') b.choices.clear();
      delayed();
    }
  };
  $('bins').onchange = (e) => {
    const el = e.target,
      group = el.closest('.bin'),
      i = +group.dataset.index,
      b = bins[i];
    if (el.tagName === 'SELECT') {
      bins[i] = bin(el.value);
      buildBins();
      search();
    }
    if (el.type === 'checkbox') {
      b.choices[el.checked ? 'add' : 'delete'](el.value);
      if (b.key === 'bands') {
        b.min = '';
        group.querySelector('[data-min]').value = '';
      }
      search();
      const replaced = [...group.querySelectorAll('input[type=checkbox]')].find((i) => i.value === el.value);
      replaced?.focus({ preventScroll: true });
    }
  };
  $('chips').onclick = (e) => {
    const btn = e.target.closest('[data-clear]');
    if (!btn) return;
    const { clear: key, value } = btn.dataset;
    if (key === 'maxPrice') $('maxPrice').value = '';
    else if (checks.includes(key)) $(key).checked = false;
    else {
      const b = bins.find((b) => b.key === key);
      if (value) b.choices.delete(value);
      else b.min = b.max = '';
      buildBins();
    }
    search();
  };
  $('showFilters').onclick = () => filterPanel(true);
  for (const id of ['hideFilters', 'shade']) $(id).onclick = () => filterPanel(false);
  $('saved').onclick = () => {
    savedOnly = !savedOnly;
    reset('');
  };
  $('explore').onclick = () => {
    savedOnly = false;
    reset('');
    filterPanel(false);
  };
  $('compare').onclick = comparison;
  $('pageSize').onchange = () => {
    current = 1;
    render();
  };
  $('pages').onchange = (e) => {
    if (e.target.id === 'jump') {
      current = parseInt(e.target.value) || 1;
      render();
    }
  };
  $('download').onclick = () => {
    const keys = [
      ...new Set([
        'sku',
        'vendor',
        'category',
        ...columns,
        'price',
        'currency',
        'date',
        'stock',
        'material',
        'curve',
        ...bins.map((b) => b.key),
      ]),
    ];
    csv('results', [
      ['part_id', ...keys, 'catalog_link'],
      ...hits.map((p) => [
        p.id,
        ...keys.map((k) => value(p, k)),
        location.origin + location.pathname + '?part=' + encodeURIComponent(p.id),
      ]),
    ]);
  };
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && document.body.classList.contains('filtering')) filterPanel(false);
    if (e.key === 'Enter' && e.target.id === 'jump') e.target.blur();
    if (
      e.key === '/' &&
      !panel.open &&
      !e.ctrlKey &&
      !e.metaKey &&
      !['INPUT', 'SELECT'].includes(e.target.tagName)
    ) {
      e.preventDefault();
      $('query').focus();
    }
  });
  panel.onclose = () => {
    // A queued close event may arrive after another part has been opened.
    if (panel.open) return;
    opened = null;
    url();
  };
  document.addEventListener('click', async (e) => {
    const el = e.target.closest('button,input,a') || e.target,
      d = el.dataset;
    if (e.target === panel) {
      const b = panel.getBoundingClientRect();
      if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom)
        panel.close();
      return;
    }
    if (!d) return;
    if (d.cat) {
      savedOnly = false;
      reset(d.cat);
      filterPanel(false);
    } else if (d.sort) {
      direction = order === d.sort ? -direction : 1;
      order = d.sort;
      search();
    } else if (d.more != null) {
      const group = el.closest('.bin'),
        b = bins[+group.dataset.index];
      b.showAll = true;
      options(b, group.querySelector('.optionlist'));
    } else if (d.delete != null) {
      bins.splice(+el.closest('.bin').dataset.index, 1);
      buildBins();
      search();
    } else if (d.restart != null) {
      if (!saved.size) savedOnly = false;
      reset();
    } else if (d.close != null) panel.close();
    else if (d.copy != null) {
      try {
        await navigator.clipboard.writeText(location.href);
        el.textContent = 'Copied!';
      } catch {
        el.textContent = 'Copy address bar';
      }
    } else if (d.samples != null) {
      const p = byId.get(opened);
      const rec = await readPart(p);
      csv('spectrum', [rec.spectrum.columns, ...rec.spectrum.samples]);
    } else if (d.save) {
      saved.has(d.save) ? saved.delete(d.save) : saved.add(d.save);
      persist();
      if (savedOnly) search();
      buttons();
      document.querySelectorAll('.save').forEach((b) => {
        if (b.dataset.save === d.save) b.outerHTML = saveButton(byId.get(d.save));
      });
    } else if (d.compare) {
      if (!selectCompare(d.compare)) el.checked = false;
    } else if (d.toggle) {
      if (selectCompare(d.toggle))
        el.innerHTML =
          icon('compare') + (compared.has(d.toggle) ? ' Remove from compare' : ' Add to compare');
    } else if (d.remove) {
      selectCompare(d.remove);
      comparison();
    } else if (d.empty != null) {
      compared.clear();
      persist();
      render();
      panel.close();
    } else if (d.page) {
      current = +d.page;
      render();
    } else if (d.mount) mounts.open([d.mount]);
    else if (d.part) detail(d.part);
    else if (e.target.closest('[data-row]') && !window.getSelection().toString())
      detail(e.target.closest('[data-row]').dataset.row);
  });
}
const available = new Set([
  'sku',
  'vendor',
  'category',
  'subtype',
  'title',
  'price',
  'date',
  'stock',
  'curve',
  'bands',
]);
async function loadPacked(path, fallback) {
  if ('DecompressionStream' in window) {
    try {
      const r = await fetch(path + '.gz');
      if (r.ok) {
        const bytes = await r.arrayBuffer();
        const body = new Response(bytes);
        return await (
          new Uint8Array(bytes)[0] === 31
            ? new Response(body.body.pipeThrough(new DecompressionStream('gzip')))
            : body
        ).json();
      }
    } catch {
      /* Uncompressed fallback for older browsers and hosts. */
    }
  }
  return fallback ? fallback() : json(path);
}
async function init() {
  try {
    meta = await json('data/manifest.json');
    parts = await loadPacked('data/index.json', async () => (await Promise.all(meta.chunks.map(json))).flat());
    byId = new Map(parts.map((p) => [p.id, p]));
    if (parts.length !== meta.count || byId.size !== meta.count) throw Error('Catalog version mismatch');
    for (const p of parts) {
      p.text = clean(
        [
          p.id,
          p.sku,
          p.title,
          p.subtype,
          p.material,
          p.mount,
          p.coating,
          category(p.category),
          vendor(p.vendor),
        ].join(' '),
      );
      p.lines = lines.filter((n) => wavelength(p, n));
      for (const k of Object.keys(p.specs || {})) available.add(k);
      for (const k of textKeys) if (p[k] != null) available.add(k);
    }
    fields = {
      vendor: 'Supplier name',
      subtype: 'Product type',
      material: 'Catalog material',
      coating: 'Coating designation',
      mount: 'Mount designation',
      bands: 'Listed band, exact center or stated design wavelength. Not a transmission guarantee.',
      ...meta.fields,
    };
    for (const k of Object.keys(fields)) if (!available.has(k)) delete fields[k];
    // Group identical product families together instead of merchandising unrelated picks.
    const orderKeys = Object.keys(categories);
    parts.sort(
      (a, b) =>
        orderKeys.indexOf(a.category) - orderKeys.indexOf(b.category) ||
        (a.price == null) - (b.price == null) ||
        meta.vendors[b.vendor] - meta.vendors[a.vendor] ||
        collator.compare(a.sku, b.sku),
    );
    saved = new Set([...saved].filter((id) => byId.has(id)));
    compared = new Set([...compared].filter((id) => byId.has(id)));
    const typed = $('query').value;
    index();
    restore();
    wire();
    if (typed) {
      $('query').value = typed;
      search();
    }
    $('items').setAttribute('aria-busy', 'false');
  } catch (error) {
    console.error(error);
    $('found').textContent = 'Catalog unavailable';
    $('items').innerHTML =
      '<div class="empty"><h2>Could not load the catalog</h2><p>Check your connection and reload the page.</p><button class="primary" id="retry">Retry</button></div>';
    $('retry').onclick = () => location.reload();
  }
}
init();
