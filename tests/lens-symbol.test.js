const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = ['optics.js', 'lens-symbol.js']
  .map((name) => fs.readFileSync(path.join(__dirname, '..', 'web', name), 'utf8'))
  .join('\n');
const draw = vm.runInNewContext(code + '\n;lensSymbol');
const row = { subtype: 'plano-convex', specs: { efl_mm: 50, design_wavelength_nm: 587.6 } };
const lens = { diameter_mm: 8, surfaces: [{ radius_mm: 5, thickness_mm: 3 }, { thickness_mm: 0 }] };

test('cross-section uses signed circular arcs, actual thickness, and a common scale', () => {
  // At semi-diameter 4 and radius 5 the rim is 2 mm from the vertex. Scale = 44/8.
  const svg = draw(row, lens);
  assert.match(svg, /Prescription section/);
  assert.match(svg, /M2.75 -22A27.5 27.5 0 0 0 2.75 22H8.25V-22Z/);
  const flipped = draw(row, { ...lens, surfaces: [{ thickness_mm: 3 }, { radius_mm: -5 }] });
  assert.match(flipped, /M-8.25 -22V22H-2.75A27.5 27.5 0 0 0 -2.75 -22Z/);
});

test('the internal glass boundary is shared by both elements', () => {
  const doublet = { diameter_mm: 8, surfaces: [{ thickness_mm: 3 }, { radius_mm: -5, thickness_mm: 2 }, {}] };
  const svg = draw(row, doublet);
  assert.match(svg, /H-8.25A27.5 27.5 0 0 0 -8.25 -22Z/);
  assert.match(svg, /M-8.25 -22A27.5 27.5 0 0 1 -8.25 22/);
});

test('missing or impossible sections cannot masquerade as prescription drawings', () => {
  for (const invalid of [undefined, { ...lens, diameter_mm: 12 }, { ...lens, surfaces: [{ radius_mm: 5, thickness_mm: 1 }, {}] }]) {
    const svg = draw(row, invalid);
    assert.match(svg, /Schematic profile/);
    assert.match(svg, /stroke-dasharray/);
    assert.doesNotMatch(svg, /NaN|Infinity/);
  }
  assert.equal(draw({ subtype: 'beam-expander' }), '');
});

test('bands determine color; no assumed band from focal design reference', () => {
  const sample = (bands) => draw({ ...row, bands }, lens);
  assert.match(sample([]), /No listed band/);
  assert.doesNotMatch(sample([[700, 400]]), /587.6|400–700/);
  assert.match(sample([[532, 532]]), /fill="#18b746"/);
  assert.match(sample([[1064, 1064]]), /IR 1064 nm/);
  assert.match(sample([[355, 355]]), /UV 355 nm/);
  const separate = sample([[633, 633], [532, 532]]);
  assert.match(separate, /532, 633 nm/);
  assert.match(separate, /fill="white"/);
  assert.doesNotMatch(separate, /#ffd000/);
  const broad = sample([[400, 700], [532, 532]]);
  assert.match(broad, /400–700 nm/);
  assert.ok(new Set(broad.match(/fill="#[a-f0-9]{6}"/g)).size > 20);
  assert.doesNotMatch(broad, /2 bands/);
});
