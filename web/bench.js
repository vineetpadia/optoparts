'use strict';
const bench = (() => {
  const key = 'opto.bench.v1';
  const roles = ['Lens', 'Mount', 'Post', 'Post holder', 'Base'];
  const blank = () => ({
    stations: [],
    target: 76.2,
    base: false,
    lift: null,
    board: '',
    margin: 5,
    extras: [],
  });
  const demo = () => ({
    ...blank(),
    board: 'standa:1B-ALE-10-20-015',
    stations: [
      { ids: ['optosigma:SLB-25-100P'], x: 40 },
      { ids: ['thorlabs:AC254-050-A'], x: 140 },
    ],
  });
  const caution =
    'Draft only. Verify retention, fasteners, engagement, permitted insertion, installed height, clearances and board attachment.';
  let nodes, hardware, boards, lenses, draft, plans, board, layout, extras, bill, tab, message;
  const isNumber = (n, max = 100000) => Number.isFinite(n) && n >= 0 && n <= max;
  function validate(d) {
    if (
      !d ||
      !Array.isArray(d.stations) ||
      d.stations.length > 16 ||
      !isNumber(d.target) ||
      !d.target ||
      typeof d.base !== 'boolean' ||
      !isNumber(d.margin) ||
      !(d.lift === null || isNumber(d.lift)) ||
      !(d.board === '' || boards.some((b) => b.id === d.board)) ||
      !Array.isArray(d.extras) ||
      d.extras.length > 100
    )
      throw Error('Invalid bench settings or unavailable board.');
    for (const s of d.stations) {
      if (!isNumber(s.x)) throw Error('Invalid station location.');
      benchModel.pathFor(nodes, s.ids);
    }
    for (const item of d.extras)
      if (
        !Number.isInteger(item.qty) ||
        item.qty < 1 ||
        item.qty > 999 ||
        !byId.has(item.forId) ||
        !hardware[item.forId]?.some((h) => h.id === item.id)
      )
        throw Error('Hardware evidence has changed.');
    return d;
  }
  function persist() {
    try {
      localStorage.setItem(key, JSON.stringify(draft));
    } catch {
      message = 'Browser storage unavailable. Copy a link to keep this bench.';
    }
  }
  async function open(ids = [], shared = null) {
    opened = null;
    showPanel('Optical bench', '<div id="benchLoading">Loading mounting and hardware evidence…</div>');
    const el = $('benchLoading');
    try {
      nodes = await mounts.graph();
      hardware ??= await loadPacked('data/hardware.json');
      if (!el.isConnected || !panel.open) return;
      boards ??= parts
        .filter((p) => p.subtype === 'optical-breadboard' && p.specs?.width_mm > 0 && p.specs?.length_mm > 0)
        .sort((a, b) => a.specs.length_mm - b.specs.length_mm || a.specs.width_mm - b.specs.width_mm);
      lenses ??= parts.filter((p) => nodes.get(p.id)?.level === 0);
      message = '';
      tab = 'Stations';
      let stored;
      try {
        stored = localStorage.getItem(key);
      } catch {}
      draft = validate(
        shared === 'demo'
          ? demo()
          : shared !== null
            ? JSON.parse(shared)
            : stored
              ? JSON.parse(stored)
              : blank(),
      );
      if (shared !== null && stored)
        message = 'Shared draft. Editing replaces the bench saved in this browser.';
      if (ids.length) {
        benchModel.pathFor(nodes, ids);
        append(ids);
        persist();
      }
      showPanel('Optical bench', '<div id="benchWork"></div>');
      panel.classList.add('benchPanel');
      $('benchWork').onclick = click;
      $('benchWork').onchange = change;
      render();
    } catch (err) {
      if (!panel.open || (!el.isConnected && !$('benchWork'))) return;
      showPanel(
        'Optical bench',
        '<p>Cannot load this bench. The link may be invalid, or the catalog may have changed. Refresh to retry.</p><button class="secondary" id="emptyBench">Start empty</button>',
      );
      $('emptyBench').onclick = () => open([], JSON.stringify(blank()));
    }
  }
  function append(ids) {
    if (draft.stations.length >= 16) {
      message = 'Bench full: remove a station before adding another.';
      return;
    }
    const x = draft.stations.length
      ? Math.min(100000, Math.max(...draft.stations.map((s) => s.x)) + 100)
      : 50;
    draft.stations.push({ ids, x });
    tab = 'Stations';
  }
  function availableHardware(p) {
    // Omit occupied mount and base taps. A ring, unlike a stud, is not
    // screened against the post interface. Do not assume it is supplied.
    const positions = plans.flatMap((s) =>
      s.parts.map((q, i) => (q === p ? { i, parts: s.parts } : null)).filter(Boolean),
    );
    const free = positions.some(
      ({ i, parts }) => (i === 1 && !parts[2]) || (i === 3 && !parts[4]) || i === 4,
    );
    return (hardware[p.id] || []).filter((h) => h.kind === 'retaining ring' || p === board || free);
  }
  function calculate() {
    const cache = new Map();
    plans = draft.stations.map((s) => {
      const k = JSON.stringify(s.ids);
      if (!cache.has(k)) cache.set(k, benchModel.rank(nodes, s.ids, draft.target, draft.base, draft.lift));
      const result = cache.get(k);
      return { ...result, ...result.options[0], x: s.x };
    });
    board = byId.get(draft.board);
    layout = benchModel.layout(plans, board, draft.margin);
    const present = new Set(plans.flatMap((plan) => plan.parts.map((p) => p.id)));
    if (board) present.add(board.id);
    const filtered = draft.extras.filter(
      (e) => present.has(e.forId) && availableHardware(byId.get(e.forId)).some((h) => h.id === e.id),
    );
    if (filtered.length !== draft.extras.length)
      message = 'Removed optional hardware for changed or occupied interfaces.';
    draft.extras = filtered;
    extras = filtered.map((e) => ({
      ...e,
      part: byId.get(e.id),
      evidence: hardware[e.forId].find((h) => h.id === e.id).evidence,
    }));
    bill = benchModel.bill(plans, board, extras);
  }
  function input(name, label, value, index = '', min = 0) {
    return `<label>${label}<input aria-label="${label}${index !== '' ? ' S' + (index + 1) : ''}" type="number" min="${min}" max="100000" step="any" placeholder="Unknown" data-setting="${name}" data-index="${index}" value="${value ?? ''}"></label>`;
  }
  function settings() {
    return `<div class="benchSettings">${input('target', 'Axis height (mm)', draft.target, '', 0.001)}${input('margin', 'Min gap (mm)', draft.margin)}
      <label>Board · length × width (mm)<select id="board"><option value="">No board selected</option>${boards.map((p) => `<option value="${esc(p.id)}" ${p === board ? 'selected' : ''}>${p.specs.length_mm} × ${p.specs.width_mm} · ${esc(p.sku)}</option>`).join('')}</select></label>
      <label class="benchCheck"><input type="checkbox" id="withBase" ${draft.base ? 'checked' : ''}>Seek bases</label>
      ${draft.base || plans.some((p) => p.parts.length === 5) ? input('lift', 'Base lift (mm)', draft.lift) : ''}</div>`;
  }
  function sketch() {
    const extent = Math.max(1, board?.specs.length_mm || 0, ...layout.zones.map((z) => z.right + 30));
    const sx = (x) => 34 + (900 * x) / extent;
    const end = board ? sx(board.specs.length_mm) : 934;
    const marks = layout.zones
      .map(({ x, left, right }, i) => {
        const c = sx(x),
          level = 22 + (i % 2) * 16;
        return `<rect x="${sx(left)}" y="51" width="${Math.max(1, sx(right) - sx(left))}" height="36" fill="#5eaaa5" fill-opacity=".35" stroke="#126059"/>
        <path d="M${c} ${level + 4}V93" stroke="#014b44"/><text x="${c}" y="${level}" text-anchor="middle">S${i + 1}</text>`;
      })
      .join('');
    return `<div class="benchSketch"><svg viewBox="0 0 968 119" role="img" aria-label="Plan view of station envelopes along the board centerline"><rect x="34" y="45" width="${end - 34}" height="48" fill="#edf3f3" stroke="#a2b5bb"/><path d="M34 69H934" stroke="#b57b00" stroke-dasharray="6 3"/>${marks}<text x="34" y="110">0</text><text x="${end}" y="110" text-anchor="end">${board ? board.specs.length_mm : Math.round(extent * 100) / 100} mm</text></svg></div>
      <div class="benchNote">Plan view · X is the post center from the left edge, not optical vertex spacing. Projected body envelopes on the centerline only. Knobs, bases, hole positions and full 3D clearance are not checked.${board ? ' Board attachment unverified.' : ''}</div>
      ${layout.problems.map((text) => `<div class="benchAlert">${esc(text)}</div>`).join('')}`;
  }
  function searchBox() {
    return `<div class="benchSearch"><input id="benchFind" type="search" autocomplete="off" aria-label="Find a lens to add" placeholder="Add a lens by part number, supplier or type…"><div id="benchHits"></div></div>`;
  }
  function find() {
    const raw = $('benchFind').value.trim().toLowerCase(),
      words = clean(raw).split(/\s+/);
    if (!raw) {
      $('benchHits').innerHTML = '';
      return;
    }
    const matches = lenses.filter((p) => words.every((w) => p.text.includes(w)));
    const exact = matches.find((p) => p.sku.toLowerCase() === raw || p.id.toLowerCase() === raw);
    const shown = exact ? [exact, ...matches.filter((p) => p !== exact)] : matches;
    $('benchHits').innerHTML =
      shown
        .slice(0, 8)
        .map(
          (p) =>
            `<button data-lens="${esc(p.id)}"><b>${esc(p.sku)}</b> ${esc(vendor(p.vendor))} · ${esc(p.title || human(p.subtype))}</button>`,
        )
        .join('') || '<div>No lens with mounting links found.</div>';
  }
  function station(plan, i) {
    const { parts: items, edges, partial, options, complete, height, aperture } = plan;
    const ids = items.map((p) => p.id),
      locked = draft.stations[i].ids.length > 1;
    const suggested = options
      .map(
        ({ parts: p, height: h }, index) =>
          `<option value="${index}">${index + 1}. ${esc(
            p
              .slice(1)
              .map((item) => item.sku)
              .join(' → '),
          )} · ${h.status}</option>`,
      )
      .join('');
    return `<section class="station"><div class="stationBar"><strong>S${i + 1}</strong> ${mounts.partLink(items[0])} ${input('x', 'X (mm)', plan.x, i)}
      <span class="matchType ${height.status === 'conditional' ? '' : 'uncertain'}">Height: ${height.status}</span>
      ${partial ? `<span class="matchType uncertain">${partial} partial</span>` : ''}
      <span class="spacer"></span><button class="link" data-duplicate="${i}">Duplicate</button><button class="square" data-drop="${i}" aria-label="Remove station ${i + 1}">${icon('close')}</button></div>
      <div class="stationPath">${items.map((p, j) => `<div><small>${roles[j]}</small>${mounts.partLink(p)}<small>${esc(vendor(p.vendor))}${j >= 2 && p.specs?.length_mm ? ` · ${p.specs.length_mm} mm` : ''}</small></div>`).join('')}</div>
      <div class="stationBody">${!complete ? `<div class="benchAlert">Incomplete: no supported continuation to ${roles[items.length]?.toLowerCase()}. Missing hardware is not costed.</div>` : ''}
      ${aperture === 1 ? '<div class="benchAlert">Mount aperture smaller than lens clear aperture. Check clipping.</div>' : ''}
      <div class="pathSelect"><label>${locked ? 'Pinned selection' : `${fmt(plan.count)} paths`} ${options.length > 1 ? `<select data-choice="${i}" aria-label="Mounting options S${i + 1}">${suggested}</select>` : ''}</label>
      ${locked ? `<button class="link" data-auto="${i}">Reset to auto</button>` : `<button class="link" data-pin="${i}">Pin path</button>`}
      <a href="?${esc(new URLSearchParams(ids.map((id) => ['chain', id])).toString())}" target="_blank" rel="noopener">Inspect chain ↗</a></div>
      <details ${!complete || height.status === 'conflict' ? 'open' : ''}><summary>${height.insertion != null ? `Required insertion ${height.insertion} mm · ` : ''}Height assumptions & interface evidence</summary><p>${esc(height.text)}</p>${edges.map((edge) => `<p>${mounts.evidence(edge)}</p>`).join('')}</details></div></section>`;
  }
  function stations() {
    if (!plans.length)
      return `<div class="empty"><h2>Start with a lens</h2><p>Search above or add a mounting chain from the catalog. The planner suggests a holder, post and post holder for each lens.</p><button class="primary" id="demoBench">Try two lenses</button></div>`;
    return `${sketch()}<div class="benchNote">Auto ranks up to eight alternatives per station by conditional height, missing evidence, clear aperture and recorded USD hardware prices. Unpinned paths can change with settings. Assumes zero lift without a base. With a base, supply its measured lift to the post-holder bottom.</div>${plans.map(station).join('')}`;
  }
  function hardwarePicker() {
    const attached = bill.rows.filter((row) => availableHardware(row.p).length);
    return `<p>Optional hardware only. One thread or clearance callout does not prove a joint. Check the opposite end, pitch, grip, screw length and what is supplied. Ring suggestions compare thread dimensions only; quantities are packs, not individual rings.</p>
      ${extras.map((h, i) => `<div class="hardwareLine"><b>${h.qty} × ${mounts.partLink(h.part)}</b> for ${esc(h.forId)}<button class="link" data-extra-remove="${i}">Remove</button></div>`).join('')}
      ${
        attached
          .map(
            ({ p }) =>
              `<details><summary>${esc(p.id)} · ${availableHardware(p).length} options</summary>${availableHardware(
                p,
              )
                .map(
                  (h) =>
                    `<div class="hardwareLine"><div>${mounts.partLink(byId.get(h.id))} · ${esc(h.kind)} <span class="matchType uncertain">${esc(human(h.status))}</span><small>${esc(h.evidence)}</small></div><button class="secondary" data-extra="${esc(h.id)}" data-for="${esc(p.id)}">+ 1</button></div>`,
                )
                .join('')}</details>`,
          )
          .join('') || '<p>No screened optional hardware for these parts.</p>'
      }`;
  }
  function totals() {
    const known = [...bill.totals]
      .map(([currency, cents]) => money({ price: cents / 100, currency }) + ' ' + currency)
      .join(' · ');
    return `${known ? `Priced items: <b>${esc(known)}</b>` : 'No recorded prices'}${bill.unknown ? ` · ${bill.unknown} unpriced units` : ''}`;
  }
  function bomView() {
    const warnings = plans.flatMap((s, i) => [
      ...(!s.complete ? [`S${i + 1}: incomplete mounting path.`] : []),
      ...(s.aperture === 1 ? [`S${i + 1}: possible aperture clipping.`] : []),
      ...(s.height.status !== 'conditional' ? [`S${i + 1}: insertion ${s.height.status}.`] : []),
      ...(s.partial ? [`S${i + 1}: ${s.partial} partial interfaces.`] : []),
    ]);
    return `${[...warnings, ...layout.problems].map((w) => `<div class="benchAlert">${esc(w)}</div>`).join('')}<p>${totals()}. Catalog snapshots, not live quotes. Unresolved or unselected hardware is excluded.</p><div class="benchTable"><table class="specTable"><thead><tr><td>Part / supplier</td><td>Used by</td><td>Qty</td><td>Unit</td><td>Subtotal</td></tr></thead><tbody>${bill.rows.map(({ p, uses, qty, amount }) => `<tr><td>${mounts.partLink(p)}<small>${esc(vendor(p.vendor))}</small></td><td>${esc(uses.join(', '))}</td><td>${qty}</td><td>${money(p)}<small>${esc(p.date)}</small></td><td>${amount == null ? '—' : money({ ...p, price: amount })}</td></tr>`).join('')}</tbody></table></div>`;
  }
  function render() {
    calculate();
    $('benchWork').innerHTML =
      `${settings()}<div class="benchMenu">${['Stations', 'Hardware', 'BOM'].map((t) => `<button data-tab="${t}" aria-pressed="${tab === t}">${t}${t === 'Hardware' && !extras.length ? '' : ` (${t === 'Stations' ? plans.length : t === 'Hardware' ? extras.length : bill.rows.length})`}</button>`).join('')}
      <span class="spacer"></span><button class="link" id="clearBench">Clear bench</button><button class="secondary" id="shareBench">Copy link</button><button class="primary" id="benchCSV" ${!bill.rows.length ? 'disabled' : ''}>BOM CSV</button></div>
      <div class="benchLimit">${caution}</div><div id="benchMessage" role="status">${esc(message)}</div>
      ${tab === 'Stations' ? searchBox() + stations() : tab === 'Hardware' ? hardwarePicker() : bomView()}`;
    if ($('benchFind')) $('benchFind').oninput = find;
    message = '';
  }
  function exportCSV() {
    csv('bench', [
      [
        'part_id',
        'supplier',
        'sku',
        'qty',
        'unit_price',
        'currency',
        'date',
        'subtotal',
        'uses',
        'station_checks',
        'limits',
        'catalog_link',
      ],
      ...bill.rows.map(({ p, qty, amount, uses }) => {
        const evidence = plans.flatMap((s, i) =>
          s.parts.includes(p)
            ? [
                `S${i + 1} X=${s.x} mm; target ${draft.target} mm; ${s.complete ? 'draft' : 'incomplete'}; aperture: ${['nominal coverage only', 'clipping risk', 'unknown'][s.aperture]}; insertion: ${s.height.status}; ${s.height.text} ${s.edges.map((e) => `${e.status}: ${e.reason}`).join(' ')}`,
              ]
            : [],
        );
        return [
          p.id,
          vendor(p.vendor),
          p.sku,
          qty,
          p.price,
          p.currency,
          p.date,
          amount,
          uses.join('; '),
          [...evidence, ...layout.problems].join(' '),
          caution,
          location.origin + location.pathname + '?part=' + encodeURIComponent(p.id),
        ];
      }),
    ]);
  }
  async function share() {
    // Freeze each displayed path in the shared draft so repricing cannot swap SKUs.
    const snapshot = {
      ...draft,
      stations: plans.map((plan) => ({ x: plan.x, ids: plan.parts.map((p) => p.id) })),
    };
    const link =
      location.origin + location.pathname + '?bench=' + encodeURIComponent(JSON.stringify(snapshot));
    try {
      await navigator.clipboard.writeText(link);
      $('shareBench').textContent = 'Copied!';
    } catch {
      window.prompt('Copy draft link', link);
    }
  }
  function change(e) {
    const el = e.target,
      d = el.dataset;
    if (el.id === 'board') draft.board = el.value;
    else if (el.id === 'withBase') draft.base = el.checked;
    else if (d.setting) {
      if (el.value === '' && d.setting === 'lift') draft.lift = null;
      else if (el.value === '' || !el.checkValidity()) {
        message = 'Enter a valid dimension in mm.';
      } else if (d.setting === 'x') draft.stations[+d.index].x = +el.value;
      else draft[d.setting] = +el.value;
    } else if (d.choice != null)
      draft.stations[+d.choice].ids = plans[+d.choice].options[+el.value].parts.map((p) => p.id);
    else return;
    render();
    persist();
  }
  function click(e) {
    const el = e.target.closest('button');
    if (!el) return;
    const d = el.dataset;
    if (el.id === 'benchCSV') return exportCSV();
    if (el.id === 'shareBench') return share();
    if (el.id === 'clearBench') {
      if (!confirm('Remove the current bench and all its selections?')) return;
      draft = blank();
      tab = 'Stations';
    } else if (el.id === 'demoBench') draft = demo();
    else if (d.tab) {
      tab = d.tab;
      render();
      panel.scrollTop = 0;
      return;
    } else if (d.drop != null) draft.stations.splice(+d.drop, 1);
    else if (d.auto != null) draft.stations[+d.auto].ids.length = 1;
    else if (d.pin != null) draft.stations[+d.pin].ids = plans[+d.pin].parts.map((p) => p.id);
    else if (d.duplicate != null) append([...draft.stations[+d.duplicate].ids]);
    else if (d.lens) append([d.lens]);
    else if (d.extraRemove != null) draft.extras.splice(+d.extraRemove, 1);
    else if (d.extra) {
      const item = draft.extras.find((h) => h.id === d.extra && h.forId === d.for);
      if (item) item.qty = Math.min(item.qty + 1, 999);
      else if (draft.extras.length < 100) draft.extras.push({ id: d.extra, forId: d.for, qty: 1 });
      else message = 'Limit reached: 100 optional lines.';
    } else return;
    render();
    persist();
    if (d.extra)
      for (const section of $('benchWork').querySelectorAll('details'))
        if (section.querySelector('button')?.dataset.for === d.for) section.open = true;
    if (d.lens || d.duplicate != null)
      $('benchWork').querySelector('.station:last-child')?.scrollIntoView({ block: 'nearest' });
  }
  return { open };
})();
