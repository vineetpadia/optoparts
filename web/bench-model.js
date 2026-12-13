'use strict';
// Independent stations on one straight beam. Never connect through an absent edge.
const benchModel = (() => {
  function pathFor(nodes, ids) {
    if (!Array.isArray(ids) || !ids.length || ids.length > 5) throw Error('Invalid mounting chain.');
    const path = ids.map((id) => nodes.get(id));
    if (!path.every((n, i) => n?.level === i && (!i || path[i - 1].after.some((e) => e.right === n))))
      throw Error('This mounting path is no longer supported.');
    return path;
  }
  function rank(nodes, ids, target, requireBase, lift) {
    const start = pathFor(nodes, ids);
    const end = requireBase || start.length === 5 ? 5 : 4;
    let best = [],
      deepest = 0,
      count = 0;
    const perMount = new Map();
    function compare(a, b) {
      const i = a.score.findIndex((s, i) => s !== b.score[i]);
      return i < 0 ? 0 : a.score[i] < b.score[i] ? -1 : 1;
    }
    function visit(path, edges) {
      const last = path.at(-1);
      if (path.length < end && last.after.length) {
        for (const edge of last.after) visit([...path, edge.right], [...edges, edge]);
        return;
      }
      // When no path reaches the requested end, show the longest actual prefix.
      if (path.length < deepest) return;
      if (path.length > deepest) {
        deepest = path.length;
        best = [];
        perMount.clear();
        count = 0;
      }
      count++;
      const parts = path.map((n) => n.part);
      const height = heightScreen(parts, target, parts.length === 5 ? lift : 0);
      const partial = edges.filter((e) => e.status === 'partial').length;
      const clear = parts[0].specs?.clear_aperture_mm,
        opening = parts[1]?.specs?.clear_aperture_mm;
      const aperture = !(clear > 0 && opening > 0) ? 2 : opening < clear ? 1 : 0;
      // Monetary tie-breaks compare only stored USD hardware prices.
      const prices = parts.slice(1).filter((p) => p.currency === 'USD' && p.price > 0);
      const score = [
        { conditional: 0, unknown: 1, conflict: 2 }[height.status],
        partial,
        aperture,
        parts.length - 1 - prices.length,
        prices.reduce((sum, p) => sum + Math.round(p.price * 100), 0),
        parts.map((p) => p.id).join('|'),
      ];
      const candidate = { score, parts, edges, height, partial, aperture };
      const mount = parts[1]?.id;
      if (!perMount.has(mount) || compare(candidate, perMount.get(mount)) < 0) perMount.set(mount, candidate);
      const index = best.findIndex((entry) => compare(candidate, entry) < 0);
      if (index !== -1 || best.length < 8) {
        best.splice(index === -1 ? best.length : index, 0, candidate);
        if (best.length > 8) best.pop();
      }
    }
    visit(
      start,
      start.slice(1).map((n, i) => start[i].after.find((e) => e.right === n)),
    );
    // Include alternate holders rather than filling every slot with different post lengths.
    const distinct = [...perMount.values()].sort(compare).slice(0, 4);
    const options = [...new Set([...distinct, ...best])].slice(0, 8).sort(compare);
    return { options, count, complete: deepest === end };
  }
  function layout(stations, board, margin) {
    // Project documented body dimensions onto the axis through each post. No
    // board hole grid, clamp footprint or retaining-ring envelope is inferred.
    const problems = [];
    const zones = stations.map(({ x, parts }, i) => {
      const s = parts[3]?.specs,
        m = parts[1]?.specs;
      const radius = (s?.diameter_mm || 0) / 2;
      const face = m?.post_axis_from_face_mm;
      const mount = face > 0 && m.thickness_mm >= face ? Math.max(face, m.thickness_mm - face) : 0;
      const half = Math.max(radius, mount);
      if (!radius || !mount) problems.push(`S${i + 1}: incomplete mount or post-holder envelope.`);
      if (board && (x - half < 0 || x + half > board.specs.length_mm || 2 * radius > board.specs.width_mm))
        problems.push(`S${i + 1}: outside board outline.`);
      return { x, half, left: x - half, right: x + half };
    });
    for (let i = 0; i < zones.length; i++)
      for (let j = 0; j < i; j++) {
        const a = zones[i],
          b = zones[j];
        if (!a.half || !b.half) continue;
        const gap = Math.round((Math.abs(a.x - b.x) - a.half - b.half) * 1e6) / 1e6;
        if (gap <= 0 || gap < margin)
          problems.push(
            `S${j + 1} / S${i + 1}: ${gap < 0 ? `${-gap} mm envelope overlap` : gap === 0 ? 'envelopes touch' : `${gap} mm gap below requested clearance`}.`,
          );
      }
    return { zones, problems };
  }
  function bill(stations, board, extras) {
    const lines = new Map();
    function add(p, qty, where) {
      if (!lines.has(p.id)) lines.set(p.id, { p, qty: 0, uses: [] });
      const row = lines.get(p.id);
      row.qty += qty;
      row.uses.push(where);
    }
    stations.forEach(({ parts }, i) => parts.forEach((p) => add(p, 1, `S${i + 1}`)));
    if (board) add(board, 1, 'Board');
    for (const extra of extras) add(extra.part, extra.qty, `Optional for ${extra.forId}: ${extra.evidence}`);
    const totals = new Map();
    let unknown = 0;
    for (const row of lines.values()) {
      const { p, qty } = row;
      if (!(p.price > 0 && p.currency)) {
        unknown += qty;
        continue;
      }
      const cents = Math.round(p.price * 100) * qty;
      row.amount = cents / 100;
      totals.set(p.currency, (totals.get(p.currency) || 0) + cents);
    }
    return { rows: [...lines.values()], totals, unknown };
  }
  return { rank, layout, bill, pathFor };
})();
