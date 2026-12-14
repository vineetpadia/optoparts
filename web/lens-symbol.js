// Lens thumbnails. Only the glass cross-section is to scale; the colored field
// is a wavelength key, not a ray trace, optical throughput or glass color.
const lensSymbol = (() => {
  function section(lens) {
    const semi = lens?.diameter_mm / 2;
    const surfaces = lens?.surfaces;
    if (!(semi > 0) || !Number.isFinite(semi) || !Array.isArray(surfaces) || surfaces.length < 2) return '';
    const edges = [];
    let vertex = 0, min = 0, max = 0;
    for (const [i, s] of surfaces.entries()) {
      // Detail JSON omits null radii (planes). Use the stable spherical sag
      // at the rim; a signed radius selects the side of the circular arc.
      const r = s.radius_mm;
      if (r != null && (!Number.isFinite(r) || Math.abs(r) < semi)) return '';
      const sag = r == null ? 0 : semi * (semi / r) / (1 + Math.sqrt(1 - (semi / r) ** 2));
      const rim = vertex + sag;
      if (i && rim <= edges[i - 1].rim) return '';
      min = Math.min(min, vertex, rim);
      max = Math.max(max, vertex, rim);
      edges.push({ rim, r });
      if (i === surfaces.length - 1) break;
      if (!Number.isFinite(s.thickness_mm) || s.thickness_mm <= 0 || s.material === 'AIR') return '';
      vertex += s.thickness_mm;
    }
    const scale = Math.min(22 / semi, 32 / (max - min));
    const h = semi * scale;
    if (!(scale > 0) || !Number.isFinite(scale)) return '';
    const x = (edge) => Number(((edge.rim - (min + max) / 2) * scale).toFixed(5));
    function arc(edge, down) {
      if (edge.r == null) return `V${down ? h : -h}`;
      const radius = Math.abs(edge.r) * scale;
      const sweep = (edge.r < 0) === down ? 1 : 0;
      return `A${radius} ${radius} 0 0 ${sweep} ${x(edge)} ${down ? h : -h}`;
    }
    return edges.slice(1).map((right, i) => {
      const left = edges[i];
      const d = `M${x(left)} ${-h}${arc(left, true)}H${x(right)}${arc(right, false)}Z`;
      return `<path d="${d}" fill="${i % 2 ? '#a3bac8' : '#e5eef3'}"/>`;
    }).join('');
  }

  // Illustrative palette, not a colorimetric transform. UV and IR are false
  // colors. Only listed intervals contribute, not the design wavelength.
  const colors = [
    [380, '#8050ad'], [405, '#733cf0'], [450, '#2663f6'], [485, '#04b4e2'],
    [510, '#00ba8a'], [532, '#18b746'], [560, '#a5cb18'], [580, '#ffd000'],
    [600, '#ff9223'], [630, '#ef382a'], [700, '#bf1734'], [780, '#872448'],
  ];
  function color(nm) {
    const i = colors.findIndex(([n]) => n >= nm);
    if (i < 0) return colors.at(-1)[1];
    if (!i || colors[i][0] === nm) return colors[i][1];
    const [a, from] = colors[i - 1], [b, to] = colors[i];
    return '#' + [1, 3, 5].map((k) => {
      const lo = parseInt(from.slice(k, k + 2), 16);
      const hi = parseInt(to.slice(k, k + 2), 16);
      return Math.round(lo + (hi - lo) * (nm - a) / (b - a)).toString(16).padStart(2, '0');
    }).join('');
  }

  // Nested fills keep all wavelengths across a tapered field, with no seams
  // between adjacent samples. Each new fill covers the previous one below y.
  function field(taper, y, paint) {
    const left = 11;
    const right = left - (taper ?? 0);
    return `<path fill="${paint}" d="M-40 ${y * left}H0L40 ${y * right}V${right}L0 ${left}H-40Z"/>`;
  }

  function spectrum(bands, taper) {
    const sorted = bands.filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b) && a > 0 && b >= a)
      .sort(([a], [b]) => a - b);
    // Remove redundant points inside a wider band, but never paint the gaps.
    const ranges = [];
    for (const [a, b] of sorted) {
      const last = ranges.at(-1);
      if (last && a <= last[1]) last[1] = Math.max(last[1], b);
      else ranges.push([a, b]);
    }
    if (!ranges.length) {
      return { beam: taper == null ? '' : field(taper, -1, '#dfe6e9'), caption: 'Band —', description: 'No listed band' };
    }
    const lines = ranges.map(([a, b]) => (a === b ? a : `${a}–${b}`));
    const region = ranges[0][0] >= 780 ? 'IR ' : ranges.at(-1)[1] < 380 ? 'UV ' : '';
    const description = `${region}${lines.join(', ')} nm`;
    const caption = lines.length === 1 ? description : `${lines.length} bands`;
    const span = 2 / ranges.length;
    let beam = '';
    ranges.forEach(([a, b], i) => {
      const top = -1 + i * span;
      const gap = i ? 0.1 : 0;
      if (gap) beam += field(taper, top, 'white');
      const steps = color(a) === color(b) ? 1 : Math.ceil(16 * span);
      for (let j = 0; j < steps; j++) {
        const nm = a + (b - a) * j / Math.max(1, steps - 1);
        beam += field(taper, top + gap + (span - gap) * j / steps, color(nm));
      }
    });
    return { beam, caption, description };
  }

  return function lensSymbol({ subtype = '', specs = {}, bands = [] }, lens) {
    const f = specs.efl_mm, d = specs.diameter_mm;
    const hasF = Number.isFinite(f) && f !== 0;
    const exact = section(lens);
    const profile = exact || schematicLensProfile(subtype, f);
    if (!profile) return '';
    const diameter = Number.isFinite(d) && d > 0 ? `Ø${d}` : '';
    const focal = hasF ? `${f < 0 ? '−' : '+'}${Math.abs(f)}` : '';
    const label = [diameter && `Diameter ${d} mm`, focal && `Effective focal length ${focal} mm`]
      .filter(Boolean).join(' · ');
    // Compress D/f into the icon, keeping the input width fixed. This is a
    // relative cue, not a calculated cone angle or a clear aperture claim.
    const taper = !hasF ? null : diameter ? 11 * Math.tanh(2 * d / f) : 6 * Math.sign(f);
    const { beam, caption, description } = spectrum(bands, taper);
    const pair = diameter && focal;
    const size = (text) => Math.min(14, (pair ? 67 : 125) / text.length);
    const title = [exact ? 'Prescription section' : 'Schematic profile', label, description].filter(Boolean).join(' · ');
    return `<svg viewBox="0 0 88 82" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${title}">
      <title>${title}. Color: listed wavelengths (UV/IR false color). Taper: schematic, not a ray trace.</title>
      <g transform="translate(44 24)">
        <g opacity="0.9">${beam}</g>
        <g stroke="#16364c" stroke-width="1.4" ${exact ? '' : 'stroke-dasharray="4 1.5"'} stroke-linejoin="round" fill="#e5eef3">${profile}</g>
      </g>
      <g font-family="Arial,sans-serif" text-anchor="middle">
        ${diameter ? `<text x="${pair ? 21 : 44}" y="63" font-size="${size(diameter)}" fill="#314f63">${diameter}</text>` : ''}
        ${pair ? '<path d="M43.5 53V64" stroke="#b6c7cc"/>' : ''}
        ${focal ? `<text x="${pair ? 66 : 44}" y="63" font-size="${size(focal)}" font-weight="bold" fill="#112f43">${focal}</text>` : ''}
        <text x="44" y="78" font-size="${caption.length > 12 ? 10 : 11.5}" fill="#415d6c">${caption}</text>
      </g>
    </svg>`;
  };
})();
