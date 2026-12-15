// Run against a built site. Check every thumbnail and export the gallery as
// one standalone SVG, using the same compiled public records as the browser.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const site = process.argv[2] || '_site';
const read = (file) => fs.readFileSync(path.join(site, file), 'utf8');
const json = (file) => JSON.parse(read(file));
const modules = [
  'optics',
  'lens-symbol',
  'filter-symbol',
  'mechanics-symbol',
  'instrument-symbol',
  'component-symbol',
  'shared',
];
const code = modules.map((name) => read(name + '.js')).join('\n');
const { art, componentSymbol, esc } = vm.runInNewContext(code + '\n;({art,componentSymbol,esc})', {
  document: { querySelectorAll: () => [] },
});
const manifest = json('data/manifest.json');
const seen = new Set();
let count = 0,
  symbols = 0,
  chunk,
  details;
for (const filename of manifest.chunks) {
  for (const row of json(filename)) {
    if (chunk !== row.chunk) {
      chunk = row.chunk;
      details = json(chunk);
    }
    assert.equal(details[row.id]?.id, row.id);
    const html = art(row, details[row.id]);
    assert.match(html, /<svg .*viewBox=.*<\/svg><\/div>$/s, row.id);
    assert.doesNotMatch(
      html,
      /NaN|Infinity|undefined|<script|<image|<foreignObject|<canvas|\shref=|\son\w+=/i,
      row.id,
    );
    for (const [, key] of html.matchAll(/ id="([^"]+)"/g)) {
      assert(!seen.has(key), `Duplicate SVG ID: ${key} on ${row.id}`);
      seen.add(key);
    }
    for (const [, key] of html.matchAll(/url\(#([^)]+)\)/g)) assert(html.includes(`id="${key}"`), row.id);
    if (html.includes('part-symbol')) symbols++;
    count++;
  }
}
assert.equal(count, manifest.count);
console.log(
  `${count} SVG thumbnails: ${symbols} engineering symbols, ${count - symbols} category illustrations.`,
);

const { groups, parts } = json('data/symbol-samples.json');
const sheet = [
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 672 ${groups.length * 186 + 100}" font-family="Arial,sans-serif" fill="#15374c">`,
  '<title>Optoparts · component symbols</title><rect width="100%" height="100%" fill="white"/>',
  '<text x="16" y="28" font-size="19" font-weight="bold" fill="#004942">Optoparts / Component symbols</text>',
  '<text x="16" y="49" font-size="11">Dimensions in mm. Schematic beams, not ray traces. UV and IR use false color.</text>',
];
for (const [i, group] of groups.entries()) {
  const y = 76 + i * 186;
  sheet.push(
    `<text x="16" y="${y}" font-size="14" font-weight="bold">${esc(group.name)}</text>`,
    `<path d="M16 ${y + 7}h640" stroke="#bbcdd0"/>`,
  );
  for (const [j, id] of group.parts.entries()) {
    const svg = componentSymbol(parts[id]);
    assert(svg, `No gallery symbol: ${id}`);
    const center = 16 + (640 * (j + 0.5)) / group.parts.length;
    sheet.push(
      svg.replace('<svg ', `<svg x="${center - 62}" y="${y + 15}" width="124" height="116" `),
      `<text x="${center}" y="${y + 148}" text-anchor="middle" font-size="11">${esc(id)}</text>`,
    );
  }
}
sheet.push('</svg>');
fs.writeFileSync(path.join(site, 'samples.svg'), sheet.join('\n'));
