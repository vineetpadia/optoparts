'use strict';
// The static graph contains direct interfaces, not transitive compatibility.
// Always reconstruct a shared draft from its IDs and the current evidence.
const mounts = (() => {
  const roles = ['optic', 'holder', 'post', 'post_holder', 'base', 'breadboard'];
  const names = ['Lens', 'Mount / holder', 'Post', 'Post holder', 'Base', 'Breadboard'];
  const plural = ['Lenses', 'Mounts & holders', 'Posts', 'Post holders', 'Bases', 'Breadboards'];
  const labels = {
    dimensions_match: 'Diameter + edge',
    thread_designation_match: 'Thread designation',
    diameter_match: 'Post diameter',
    partial: 'Partial evidence',
  };
  const limits =
    'Not a verified assembly. Check retention, thread engagement, insertion depth, clearance and installed beam height before ordering.';
  const pageSize = 12;
  let loading,
    nodes,
    chain = [],
    resume = [],
    direction = 1,
    candidates = [],
    page = 0;

  async function load() {
    const graph = await loadPacked('data/relationships.json');
    const result = new Map();
    for (const [id, role] of Object.entries(graph.roles)) {
      if (!byId.has(id) || !roles.includes(role)) throw Error('Catalog changed');
      result.set(id, { part: byId.get(id), level: roles.indexOf(role), before: [], after: [] });
    }
    for (const [a, b, status, index] of graph.links) {
      const left = result.get(a),
        right = result.get(b);
      if (left.level + 1 !== right.level || !Object.hasOwn(labels, status) || !graph.reasons[index])
        throw Error('Invalid link');
      const edge = { left, right, status, reason: graph.reasons[index] };
      left.after.push(edge);
      right.before.push(edge);
    }
    for (const { part, before, after } of result.values()) {
      if (part.links !== before.length + after.length) throw Error('Catalog changed');
    }
    return result;
  }
  function active() {
    return panel.open && $('mountWork') ? chain.map((n) => n.part.id) : [];
  }
  function updateResume(ids) {
    resume = ids;
    $('resumeChain').hidden = !ids.length;
    $('resumeChain').querySelector('span').textContent = `(${ids.length})`;
  }
  function init() {
    const ids = readList('chain');
    if (ids.length > 1 && ids.length <= roles.length && ids.every((id) => byId.get(id)?.links))
      updateResume(ids);
    $('resumeChain').onclick = () => open(resume);
  }
  function connection(a, b) {
    return a.after.find((edge) => edge.right === b);
  }
  async function graph() {
    loading ??= load();
    try {
      return await loading;
    } catch (error) {
      loading = null;
      throw error;
    }
  }
  async function open(ids) {
    opened = null;
    showPanel('Mounting links', '<div id="loadingMounts" role="status">Loading mechanical interfaces…</div>');
    const target = $('loadingMounts');
    try {
      nodes = await graph();
    } catch {
      loading = null;
      if (panel.open && target.isConnected)
        target.innerHTML = 'Unable to load mounting links. Refresh the catalog and retry.';
      return;
    }
    if (!panel.open || !target.isConnected) return;
    const draft = ids.map((id) => nodes.get(id));
    if (
      !draft.length ||
      draft.length > roles.length ||
      !draft.every((n, i) => n && (!i || connection(draft[i - 1], n)))
    ) {
      target.textContent =
        'This chain has an unknown part or an unsupported interface. Open a part to start a new chain.';
      return;
    }
    chain = draft;
    showPanel('Mounting links', `<div id="mountWork"></div>`);
    panel.classList.add('mountPanel');
    draw(1);
  }
  const other = (edge) => (direction === 1 ? edge.right : edge.left);
  const beyond = (node) => (direction === 1 ? node.after : node.before);
  function apertureWarning(edge) {
    if (edge.left.level !== 0) return '';
    const lens = edge.left.part.specs?.clear_aperture_mm,
      mount = edge.right.part.specs?.clear_aperture_mm;
    return mount > 0 && mount < lens
      ? `Holder aperture ${mount} mm is smaller than lens clear aperture ${lens} mm. Check for clipping.`
      : '';
  }
  function evidence(edge) {
    const warning = apertureWarning(edge);
    return `<span class="matchType ${edge.status === 'partial' ? 'uncertain' : ''}">${labels[edge.status]}</span> ${esc(edge.reason)}${warning ? `<div class="apertureNote">${esc(warning)}</div>` : ''}`;
  }
  function description(node) {
    const p = node.part;
    const specs = [
      ['efl_mm', 'EFL'],
      ['clear_aperture_mm', 'Clear Ø'],
      ['diameter_mm', 'Ø'],
      ['length_mm', 'Length'],
      ['post_hole_depth_mm', 'Bore depth'],
    ];
    return specs
      .filter(([k]) => p.specs?.[k] != null)
      .map(([k, label]) => `${label} ${p.specs[k]} mm`)
      .join(' · ');
  }
  function review() {
    const prices = new Map();
    let unpriced = 0;
    const rows = chain.map(({ part: p }) => {
      if (p.price == null) unpriced++;
      else prices.set(p.currency, (prices.get(p.currency) || 0) + Math.round(p.price * 100));
      return `<tr><td>${partLink(p)}<small>${esc(vendor(p.vendor))}</small></td><td>${esc(p.title || human(p.subtype))}</td><td>${money(p)}<small>${esc(p.date)}</small></td></tr>`;
    });
    const subtotal = [...prices]
      .map(([currency, cents]) => money({ currency, price: cents / 100 }) + ' ' + currency)
      .join(' · ');
    const partials = chain.slice(1).filter((n, i) => connection(chain[i], n).status === 'partial').length;
    $('chainChoices').innerHTML = `<section class="chainReview"><h3>Draft bill of materials</h3>
      <table class="specTable"><thead><tr><td>Part number</td><td>Description</td><td>Unit price</td></tr></thead><tbody>${rows.join('')}</tbody></table>
      <p>${subtotal ? `Priced items only: <b>${esc(subtotal)}</b>. ` : ''}${unpriced ? `${unpriced} unpriced. ` : ''}One of each, at recorded prices. Fasteners and adapters are not included.</p>
      <h3>Checks before ordering</h3>
      <p>${partials ? `${partials} interface${partials === 1 ? ' has' : 's have'} partial evidence. Check the missing specifications shown in the chain.` : 'Only the stated interface properties were screened.'}</p>
      <p>${limits}</p><p>Remove an end part to see alternatives, or export this draft with the interface evidence.</p></section>`;
  }
  function partLink(p) {
    return `<a href="?part=${encodeURIComponent(p.id)}" title="Open specifications and sources in a new tab" target="_blank" rel="noopener">${esc(p.sku)} ${icon('external')}</a>`;
  }
  function summary(node, i) {
    const p = node.part;
    const canRemove = chain.length > 1 && (i === 0 || i === chain.length - 1);
    return `<li><div class="chainStep"><div><small>${names[node.level]}</small>${partLink(p)}<div>${esc(vendor(p.vendor))} · ${money(p)}</div></div>
      ${canRemove ? `<button class="square" data-trim="${i}" aria-label="Remove ${esc(p.sku)}">${icon('close')}</button>` : ''}</div>
      ${i + 1 < chain.length ? `<div class="chainEvidence">${evidence(connection(node, chain[i + 1]))}</div>` : ''}</li>`;
  }
  function draw(preferred) {
    const head = chain[0],
      tail = chain.at(-1);
    const ids = active();
    if (ids.length > 1) {
      updateResume(ids);
      try {
        localStorage.setItem('opto.chain', JSON.stringify(ids));
      } catch {
        /* Sharing and export still work. */
      }
    }
    url();
    const ends = [
      { dir: 1, level: tail.level + 1, edges: tail.after },
      { dir: -1, level: head.level - 1, edges: head.before },
    ].filter((end) => names[end.level]);
    const chosen =
      preferred === 0
        ? null
        : ends.find((end) => end.dir === preferred && end.edges.length) ||
          ends.find((end) => end.edges.length);
    const tabs = ends
      .map(
        ({ dir, level, edges }) =>
          `<button data-end="${dir}" aria-pressed="${chosen?.dir === dir}" ${!edges.length ? 'disabled' : ''}>${plural[level]} (${fmt(edges.length)})</button>`,
      )
      .join('');
    const next = names[tail.level + 1];
    const gap =
      next && !tail.after.length
        ? `<div class="chainGap">No supported link to a ${next.toLowerCase()} in this catalog. This does not rule out a physical fit.</div>`
        : '';
    $('mountWork').innerHTML =
      `<section class="chainDraft"><h3>Mounting chain <span>${chain.length} ${chain.length === 1 ? 'part' : 'parts'}</span></h3>
      <ol>${chain.map(summary).join('')}</ol>${gap}
      <div class="chainLimit">${limits}</div>
      <div class="chainActions"><button class="secondary" data-copy>${icon('link')} Copy link</button><button class="secondary" id="mountExport">${icon('download')} BOM CSV</button></div></section>
      <section class="chainOptions"><div class="chainTabs">${tabs}<button data-end="0" aria-pressed="${!chosen}">Review BOM</button></div><div id="chainChoices"></div></section>`;
    $('mountExport').onclick = exportBOM;
    if (head.level === 0 && tail.level <= 4) {
      const add = document.createElement('button');
      add.className = 'primary';
      add.id = 'toBench';
      add.textContent = chain.length === 1 ? 'Auto-build on bench' : 'Add chain to bench';
      add.onclick = () => bench.open(ids);
      $('mountExport').after(add);
    }
    $('mountWork').onclick = handle;
    panel.scrollTop = 0;
    if (!chosen) {
      review();
      return;
    }
    direction = chosen.dir;
    candidates = [...chosen.edges].sort(
      (a, b) =>
        (a.status === 'partial') - (b.status === 'partial') ||
        Number(!beyond(other(a)).length) - Number(!beyond(other(b)).length) ||
        (other(a).part.price == null) - (other(b).part.price == null) ||
        collator.compare(other(a).part.id, other(b).part.id),
    );
    const further = plural[chosen.level + direction];
    $('chainChoices').innerHTML =
      `<div class="chainSearch"><input id="findLink" type="search" aria-label="Search mounting candidates" placeholder="Search supplier, part number or type…">
      <label><input type="checkbox" id="hidePartial">Hide partial links</label>
      ${further && candidates.some((e) => beyond(other(e)).length) ? `<label><input type="checkbox" id="hasNext">Links to ${further.toLowerCase()}</label>` : ''}</div>
      <div id="matchCount" role="status"></div><div id="matchRows"></div><div id="moreLinks"></div>`;
    $('chainChoices').oninput = () => {
      page = 0;
      list();
    };
    page = 0;
    list();
  }
  function list() {
    const words = clean($('findLink').value).split(/\s+/);
    const hide = $('hidePartial').checked,
      next = $('hasNext')?.checked;
    const matches = candidates.filter(
      (edge) =>
        !(hide && edge.status === 'partial') &&
        (!next || beyond(other(edge)).length) &&
        words.every((w) => other(edge).part.text.includes(w)),
    );
    const start = page * pageSize,
      shown = matches.slice(start, start + pageSize);
    $('matchCount').textContent = matches.length
      ? `${fmt(start + 1)}–${fmt(start + shown.length)} of ${fmt(matches.length)} candidates · Select a part number for sources`
      : 'No candidates match these filters.';
    $('matchRows').innerHTML = shown
      .map((edge) => {
        const node = other(edge),
          p = node.part,
          count = beyond(node).length;
        return `<div class="matchRow"><div><div class="matchName">${partLink(p)} <span>${esc(vendor(p.vendor))} · ${esc(human(p.subtype))}</span></div>
        <div class="matchSpec">${esc(description(node))}</div>
        <div class="matchReason">${evidence(edge)}</div>
        ${count ? `<div class="nextCount">${icon('link')} ${plural[node.level + direction]} (${fmt(count)})</div>` : ''}</div>
        <div class="matchAdd"><button class="secondary" data-attach="${esc(p.id)}" aria-label="Add ${esc(p.sku)}">+ Add</button><small>${money(p)}</small></div></div>`;
      })
      .join('');
    $('moreLinks').innerHTML =
      matches.length > pageSize
        ? `<button data-turn="-1" class="secondary" ${!page ? 'disabled' : ''}>Previous</button><button data-turn="1" class="secondary" ${start + pageSize >= matches.length ? 'disabled' : ''}>Next</button>`
        : '';
    $('matchRows').scrollTop = 0;
  }
  function handle(event) {
    const d = event.target.closest('button')?.dataset;
    if (!d) return;
    if (d.end) {
      draw(Number(d.end));
      $('chainChoices').scrollIntoView({ block: 'nearest' });
    }
    if (d.turn) {
      page += Number(d.turn);
      list();
      $('matchCount').scrollIntoView({ block: 'nearest' });
    }
    if (d.trim != null) {
      const index = +d.trim;
      chain.splice(index, 1);
      draw(index === 0 ? -1 : 1);
    }
    if (d.attach) {
      const node = nodes.get(d.attach);
      if (!candidates.some((edge) => other(edge) === node)) return;
      if (direction === 1) chain.push(node);
      else chain.unshift(node);
      draw(direction);
    }
  }
  function exportBOM() {
    csv('mounting-chain', [
      [
        'role',
        'part_id',
        'supplier',
        'part_number',
        'qty',
        'snapshot_price',
        'currency',
        'price_date',
        'interface_from',
        'evidence_level',
        'evidence',
        'limits',
        'part_link',
      ],
      ...chain.map(({ part: p, level }, i) => {
        const previous = chain[i - 1],
          edge = previous && connection(previous, chain[i]);
        return [
          roles[level],
          p.id,
          vendor(p.vendor),
          p.sku,
          1,
          p.price,
          p.currency,
          p.date,
          previous?.part.id,
          edge?.status,
          edge ? [edge.reason, apertureWarning(edge)].join(' ').trim() : '',
          limits,
          location.origin + location.pathname + '?part=' + encodeURIComponent(p.id),
        ];
      }),
    ]);
  }
  return { init, open, active, graph, partLink, evidence };
})();
