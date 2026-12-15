const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = (file) => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const json = (file) => JSON.parse(read(`data/${file}.json`));
// Exercise the actual rendering helpers, including palette and unique gradient IDs.
const draw = vm.runInNewContext(
  [
    read('web/optics.js'),
    read('web/filter-symbol.js'),
    read('web/component-symbol.js'),
    ';(part => filterSymbol(part, symbolKit))',
  ].join('\n'),
);
function reference(sku) {
  const p = json(`parts/midopt/${sku}`);
  p.spectrum = json(`vendor_spectra/midopt/${sku}`);
  return p;
}

test('approved MidOpt previews keep sampled peaks, useful bands and axis', () => {
  for (const [sku, peak, caption] of [
    ['BP525', '94.4', '500–555 nm'],
    ['LP530', '99.4', '545–1100 nm'],
    ['NF550', '94.2', '395–475 / 605–700'],
    ['DB475_850', '94.8', '460–490 / 830–870'],
  ]) {
    const s = draw(reference(sku));
    assert.equal(s.value, `Peak ${peak}%`);
    assert.equal(s.caption, caption);
    assert.match(s.note, /350–1100 nm/);
    assert.match(s.drawing, /L83 45H5Z/);
    const [, id] = s.drawing.match(/url\(#([^)]+)\)/);
    assert.ok(s.drawing.includes(`id="${id}"`));
  }
});

test('estimates are labeled and plotted only across sampled spans', () => {
  const p = json('parts/chroma/ET640_20m');
  p.spectrum = json('spectra/chroma/ET640_20m');
  const s = draw(p);
  assert.match(s.value, /Est\./);
  assert.match(s.note, /estimate.*550\.74–700 nm/);
  p.spectrum.samples = [
    [200, 0],
    [210, 50],
    [290, 30],
    [300, 100],
  ];
  const g = draw(p);
  assert.match(g.drawing, /M5.00,45.00L12.80,25.00M75.20,33.00L83.00,5.00/);
  assert.doesNotMatch(g.drawing, /linearGradient/);
  assert.equal(g.caption, '200–300 nm');
});

test('outliers do not become performance claims; invalid axes are not plotted', () => {
  const p = reference('LP900');
  assert.match(draw(p).note, /omitted/);
  p.spectrum.samples = [
    [1000, 105],
    [1100, 50],
    [1200, 90],
    [1300, -2],
  ];
  const s = draw(p);
  assert.equal(s.value, 'Max* 90.0%');
  assert.match(s.drawing, /M31.00,25.00L57.00,9.00/);
  for (const bad of [
    null,
    [],
    [[1, 1]],
    [
      [2, 0],
      [2, 1],
    ],
    [
      [2, 0],
      [1, 1],
    ],
    [
      [1, 0],
      [2, NaN],
    ],
  ]) {
    p.spectrum.samples = bad;
    assert.equal(draw(p), null);
  }
});

test('schematics only report explicit specs; no implied bandwidth or cut', () => {
  const p = json('parts/edmund/39-383');
  const notch = draw(p);
  assert.equal(notch.value, 'CWL 1030 nm');
  assert.equal(notch.caption, 'BW 51.5 nm');
  assert.match(notch.note, /Schematic/);
  assert.equal(draw(json('parts/edmund/48-524')).value, 'OD 0.3');
  p.component.bandwidth_nm = null;
  assert.doesNotMatch(draw(p).caption, /BW/);
  p.component.subtype = 'bandpass';
  assert.notEqual(draw(p).drawing, notch.drawing);
  p.component.subtype = 'longpass';
  assert.equal(draw(p), null);
  p.component.cut_wavelength_nm = 650;
  assert.equal(draw(p).value, '650 nm');
  p.category = 'mirror';
  assert.equal(draw(p), null);
});
