const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = (file) => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const code = ['optics', 'lens-symbol', 'shared', 'sample-symbols']
  .map((name) => read(`web/${name}.js`))
  .join('\n');
const draw = vm.runInNewContext(code + '\n;sampleSymbol', { document: { querySelectorAll: () => [] } });
const groups = JSON.parse(read('web/sample-groups.json'));
function part(id) {
  const [vendor, sku] = id.split(':');
  const file = `${vendor}/${sku.replace(/[^A-Za-z0-9._-]/g, '_')}`;
  const p = JSON.parse(read(`data/parts/${file}.json`));
  if (p.category === 'filter') p.spectrum = JSON.parse(read(`data/vendor_spectra/${file}.json`));
  return p;
}

test('all preview tiles are backed by distinct, renderable catalog records', () => {
  const ids = groups.flatMap((group) => group.parts);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ids) {
    const p = part(id);
    assert.equal(p.id, id);
    const svg = draw(p);
    assert.match(svg, /^<svg .*role="img" aria-label=".+"/);
    assert.doesNotMatch(svg, /NaN|undefined|Infinity|null/);
    for (const [, key] of svg.matchAll(/url\(#([^)]+)\)/g)) assert.ok(svg.includes(`id="${key}"`));
  }
});

test('the wider branch changes with the R:T ratio', () => {
  for (const [sku, r, t] of [
    ['13-417', 30, 70],
    ['13-432', 70, 30],
    ['13-829', 90, 10],
  ]) {
    const svg = draw(part(`edmund:${sku}`));
    assert.ok(svg.includes(`${r}R : ${t}T`));
    const [, left, right] = svg.match(/M([\d.]+) [\d.]+V1H([\d.]+)/);
    const [, top, bottom] = svg.match(/M[\d.]+ ([\d.]+)H85V([\d.]+)/);
    assert.ok(Math.abs((right - left) / (top - bottom) - r / t) < 1e-8);
  }
});

test('sparkline and peak respond to the numerical curve, not the part number', () => {
  const p = part('midopt:BP525');
  assert.match(draw(p), /Peak 94\.4%/);
  p.spectrum.samples = [
    [350, 0],
    [725, 50],
    [1100, 0],
  ];
  const svg = draw(p);
  assert.match(svg, /Peak 50\.0%/);
  assert.ok(svg.includes('M5.00,45.00L44.00,25.00L83.00,45.00'));
});
