const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = (file) => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const draw = vm.runInNewContext(
  [
    read('web/mechanics-symbol.js'),
    read('web/component-symbol.js'),
    ';(c => mechanicsSymbol(c, symbolKit))',
  ].join('\n'),
);
const record = (id) => JSON.parse(read(`data/parts/${id.replace(':', '/')}.json`)).component;

test('approved examples preserve all four drawings with evidence-qualified labels', () => {
  for (const [id, value, caption] of [
    ['edmund:13-787', 'Ø25/25.4', 'M4 x 0.7'],
    ['edmund:72-761', 'Ø12.7 × 25.4', 'M4 x 0.7'],
    ['edmund:58-970', 'Post Ø12.7', 'M6 x 1'],
    ['optosigma:TSD-401C', 'X ±6.5', 'Travel (mm)'],
  ]) {
    const c = record(id);
    const s = draw(c);
    assert.match(s.drawing, /<path /);
    assert.equal(s.value, value);
    assert.equal(s.caption, caption);
    assert.match(s.note, /No fit implied/);
  }
});

test('mount and holder never substitute outer diameter, aperture or unspecified size', () => {
  for (const subtype of ['lens-mount', 'post-holder', 'fixed-lens-holder']) {
    const c = { subtype, diameter_mm: 25, clear_aperture_mm: 10, attributes: { optic_size_mm: 20 } };
    assert.equal(draw(c), null);
    c.attributes = { optic_diameter_mm: 15, post_diameter_mm: 12 };
    const s = draw(c);
    assert.equal(s.value, subtype === 'post-holder' ? 'Post Ø12' : 'Ø15');
    assert.match(s.note, /Accepted/);
    assert.doesNotMatch(s.drawing, /M41 47|M52 20|M35 32/);
  }
});

test('stud symbol requires explicit preinstallation; long labels stay bounded', () => {
  const c = record('edmund:72-761');
  c.length_mm = 304.8;
  for (const stud_preinstalled of [undefined, false, 'true']) {
    c.attributes.stud_preinstalled = stud_preinstalled;
    const s = draw(c);
    assert.doesNotMatch(s.drawing, /V3H47/);
    assert.doesNotMatch(s.caption, /M4/);
    assert.equal(s.value, 'Ø12.7×304.8');
    assert.ok(s.caption.length <= 16);
  }
  c.attributes.stud_preinstalled = true;
  delete c.attributes.stud;
  assert.doesNotMatch(draw(c).drawing, /V3H47/);
});

test('travel limits need both endpoints; asymmetric or different ranges stay distinct', () => {
  const c = record('optosigma:TSD-401C');
  const a = c.attributes;
  delete a.travel_x_min_mm;
  assert.equal(draw(c), null);
  a.travel_x_min_mm = 0;
  a.axes = 'XY';
  assert.equal(draw(c).value, 'X 0…6.5');
  a.travel_x_min_mm = -6.5;
  a.travel_y_min_mm = -2;
  a.travel_y_max_mm = 2;
  assert.equal(draw(c).value, 'X ±6.5');
  a.travel_y_max_mm = 6.5;
  a.travel_y_min_mm = -6.5;
  assert.equal(draw(c).value, 'XY ±6.5');
  a.axes = 'Z';
  assert.equal(draw(c), null);
});

test('unqualified travel means neither symmetric stroke nor a specific axis or platform', () => {
  const c = { subtype: 'linear-stage', width_mm: 40, length_mm: 50, attributes: { travel_mm: 12 } };
  const s = draw(c);
  assert.equal(s.value, '12 mm');
  assert.equal(s.caption, 'Travel');
  assert.doesNotMatch(s.note, /40|50|platform/i);
  c.attributes = { travel_mm: '±3.5', axes: 'X' };
  assert.equal(draw(c).value, '±3.5 mm');
  for (const travel_mm of [0, -1, NaN, Infinity, '<svg>', '±', null]) {
    assert.equal(draw({ ...c, attributes: { travel_mm } }), null);
  }
  assert.equal(draw(null), null);
  assert.equal(draw({ ...c, subtype: 'rotation-stage' }), null);
});
