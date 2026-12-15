'use strict';
function sampleTile(part) {
  const type = part.component?.subtype || part.mirror?.shape || part.lens?.lens_type || part.category;
  const name =
    {
      'cube-nonpolarizing': 'Nonpolarizing cube',
      '90deg': 'Off-axis mirror',
      'fiber-optic': 'Fiber collimator',
      'fixed-focal-length': 'Imaging lens',
      'plano-convex': part.category === 'cylindrical-lens' ? 'Cylindrical lens' : 'Plano-convex',
      'linear-film': 'Linear film',
      'linear-glass': 'Linear glass',
      ruled: 'Ruled grating',
    }[type] || human(type);
  return `<a href="./?part=${encodeURIComponent(part.id)}" title="${esc(vendor(part.vendor))} · ${esc(part.title || part.part_number)}">
    ${componentSymbol(part)}<b>${esc(part.part_number)}</b><small>${esc(name)}</small></a>`;
}
async function showSamples() {
  const response = await fetch('data/symbol-samples.json');
  if (!response.ok) throw Error('Missing sample data');
  const { groups, parts } = await response.json();
  $('groups').innerHTML = groups
    .map(
      (group) => `<section id="${esc(group.id)}">
    <h2>${esc(group.name)}</h2><p>${esc(group.note)}</p>
    <div class="grid">${group.parts.map((id) => sampleTile(parts[id])).join('')}</div>
  </section>`,
    )
    .join('');
  const target = $(location.hash.slice(1));
  if (target?.tagName === 'SECTION') target.scrollIntoView();
}
$('size').onclick = () => {
  const compact = $('groups').classList.toggle('compact');
  $('size').setAttribute('aria-pressed', String(compact));
  $('size').textContent = compact ? 'Enlarge' : 'Catalog size';
};
showSamples().catch((error) => {
  console.error(error);
  $('groups').textContent = 'Could not load the sample records. Refresh to retry.';
});
