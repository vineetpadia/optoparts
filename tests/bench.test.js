// Run with node --test tests/bench.test.js. No browser or npm dependencies.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = ['height.js', 'bench-model.js']
  .map((name) => fs.readFileSync(path.join(__dirname, '..', 'web', name), 'utf8'))
  .join('\n');
const { heightScreen, benchModel } = vm.runInNewContext(code + '\n;({heightScreen, benchModel})');
function part(id, subtype, specs, price = 1) {
  return { id, subtype, specs, price, currency: 'USD' };
}
const lens = part('a', 'plano-convex', { clear_aperture_mm: 22 });
const mount = part('edmund:13-787', 'lens-mount', {
  post_axis_from_face_mm: 6,
  thickness_mm: 12,
  centerline_height_mm: 25.4,
  clear_aperture_mm: 23,
});
const post = part('edmund:72-762', 'post', { length_mm: 38.1 });
const holder = part('edmund:58-971', 'post-holder', {
  length_mm: 38.1,
  diameter_mm: 25.4,
  locking_screw_axis_from_top_mm: 12.7,
  bore_floor_thickness_mm: 6.35,
  post_hole_depth_mm: 31.75,
});
const base = part('base', 'table-clamp', { thickness_mm: 9 }, null);
const parts = [lens, mount, post, holder];
function graph() {
  const nodes = new Map();
  function add(p, level) {
    nodes.set(p.id, { level, part: p, after: [] });
    return nodes.get(p.id);
  }
  let tail = add(lens, 0);
  for (const [i, p] of [mount, post, holder, base].entries()) {
    const child = add(p, i + 1);
    tail.after.push({ left: tail, right: child, status: i === 0 ? 'partial' : 'diameter_match' });
    tail = child;
  }
  return nodes;
}
test('strict insertion boundaries, missing lifts and unsupported geometry', () => {
  const s = heightScreen(parts, 76.2, 0);
  assert.equal(s.status, 'conditional');
  assert.equal(s.postTop, 50.8);
  assert.equal(s.insertion, 25.4);
  for (const target of [88.9, 69.85, 101.6]) assert.equal(heightScreen(parts, target, 0).status, 'conflict');
  assert.equal(heightScreen([...parts, base], 76.2, null).status, 'unknown');
  assert.equal(heightScreen([...parts, base], 76.2, 9).status, 'conflict');
  assert.equal(heightScreen([lens, { ...mount, id: 'other' }, post, holder], 76.2, 0).status, 'unknown');
});
test('dual-face holder uses only the height for the actual post stud', () => {
  const dual = {
    axisDatum: 'D from M6 mounting face only',
    specs: { optical_axis_height_mm: 25, inch_face_axis_height_mm: 25.4 },
  };
  const screen = (stud) => heightScreen([lens, dual, { ...post, stud }, holder], 76.2, 0);
  assert.equal(screen('M6 x 1').postTop, 51.2);
  assert.equal(screen('1/4-20').postTop, 50.8);
  assert.equal(screen('M6').status, 'unknown');
  delete dual.specs.inch_face_axis_height_mm;
  assert.equal(screen('1/4-20').postTop, null);
});
test('ranking prefers conditional geometry; locked paths cannot silently change or skip interfaces', () => {
  const g = graph(),
    short = {
      part: { ...post, id: 'edmund:short', specs: { length_mm: 25.4 }, price: 0.01 },
      level: 2,
      after: g.get(post.id).after,
    };
  g.set(short.part.id, short);
  g.get(mount.id).after.unshift({ right: short });
  const draft = benchModel.rank(g, ['a'], 76.2, false, null);
  assert.equal(draft.count, 2);
  assert.equal(draft.complete, true);
  assert.equal(draft.options[0].parts[2].id, post.id);
  assert.equal(draft.options[0].partial, 1);
  assert.equal(
    benchModel.rank(g, ['a', mount.id, short.part.id], 76.2, false, null).options[0].height.status,
    'conflict',
  );
  assert.throws(() => benchModel.rank(g, ['a', post.id], 76.2, false, null));
  g.get(holder.id).after = [];
  assert.equal(benchModel.rank(g, ['a'], 76.2, true, null).complete, false);
});
test('checks overlaps, board limits, requested gaps and absent envelopes', () => {
  const board = { specs: { length_mm: 200, width_mm: 100 } };
  const issues = (...xs) =>
    benchModel
      .layout(
        xs.map((x) => ({ x, parts })),
        board,
        5,
      )
      .problems.join(' ');
  assert.equal(issues(40, 140), '');
  assert.match(issues(50, 60), /overlap/);
  assert.match(issues(40, 68), /below requested/);
  assert.match(issues(199), /outside/);
  assert.match(benchModel.layout([{ x: 45, parts: [lens] }], board, 0).problems.join(' '), /incomplete/);
});
test('grouped quantities, optional hardware and prices are kept by currency', () => {
  const euro = { ...post, id: 'extra', currency: 'EUR', price: 0.11 };
  const bill = benchModel.bill([{ parts }, { parts }], base, [
    { part: euro, qty: 3, forId: mount.id, evidence: 'One end' },
  ]);
  assert.equal(bill.rows.length, 6);
  assert.equal(bill.rows[0].qty, 2);
  assert.equal(bill.unknown, 1);
  assert.equal(bill.totals.get('USD'), 800);
  assert.equal(bill.totals.get('EUR'), 33);
  assert.equal(bill.rows.find((row) => row.p === base).amount, undefined);
});
