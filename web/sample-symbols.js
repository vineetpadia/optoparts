'use strict';
// Preview renderers for the selected gallery records only. Not catalog-wide
// defaults: e.g. a polarizing cube need not have a fixed R:T power split.
const sampleSymbol = (() => {
  let serial = 0;
  const ink = '#15374c';
  const glass = '#deedf3';
  const metal = '#b4c7d0';
  const path = (d, fill = 'none', stroke = ink, width = 1.5) =>
    `<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${width}" stroke-linejoin="round"/>`;
  const circle = (x, y, r, fill = 'white', stroke = ink, width = 1.5) =>
    `<circle cx="${x}" cy="${y}" r="${r}" stroke="${stroke}" stroke-width="${width}" fill="${fill}"/>`;
  const light = (d, color) => path(d, color, 'none');
  const label = (x, y, text, size, bold = false) =>
    `<text x="${x}" y="${y}" text-anchor="middle" fill="${bold ? ink : '#415d6c'}" font-size="${size}" font-weight="${bold ? 700 : 400}">${esc(text)}</text>`;

  function gradient(lo, hi, horizontal) {
    if (lo === hi || hi < 380 || lo >= 780) return { paint: wavelengthColor(lo), defs: '' };
    const id = `wavelength-${++serial}`;
    const stops = Array.from(
      { length: 41 },
      (_, i) => `<stop offset="${i / 40}" stop-color="${wavelengthColor(lo + ((hi - lo) * i) / 40)}"/>`,
    ).join('');
    return {
      paint: `url(#${id})`,
      defs: `<linearGradient id="${id}" x2="${+horizontal}" y2="${+!horizontal}">${stops}</linearGradient>`,
    };
  }

  // A vertical SVG gradient on a sloping beam cuts colors off at each end.
  // Sweep the palette along the two boundary lines instead.
  function ribbon(x1, top, bottom, x2, endTop, endBottom, lo, hi) {
    let markup = '';
    for (let i = 0; i < 20; i++) {
      const t = i / 20;
      const d = `M${x1} ${top + t * (bottom - top)}L${x2} ${endTop + t * (endBottom - endTop)}V${endBottom}L${x1} ${bottom}Z`;
      markup += light(d, wavelengthColor(lo + ((hi - lo) * i) / 19));
    }
    return markup;
  }

  function mirror(m, beam, turn, lo, hi) {
    if (m.shape === 'flat') {
      return (
        light('M4 20H53L39 34H4Z', beam) +
        light('M39 34V2H53V20Z', turn) +
        path('M32 41L66 7L72 13L38 47Z', metal) +
        path('M32 41L66 7', 'none', ink, 2.6)
      );
    }
    const concave = m.shape === 'concave';
    const middle = concave ? 77 : 47;
    return (
      ribbon(5, 2, 14, 71, 18, 30, lo, hi) +
      ribbon(71, 18, 30, 5, concave ? 38 : 29, concave ? 43 : 50, lo, hi) +
      path(`M62 3Q${middle} 25 62 47H77V3Z`, metal) +
      path(`M62 3Q${middle} 25 62 47`, 'none', ink, 2.4) +
      light('M16 6L23 12L14 15Z M21 32L14 39L23 41Z', ink)
    );
  }

  function splitter(c, beam, turn) {
    const ratio = c.attributes['split_ratio_R:T'];
    const [r, t] = ratio.split(':').map(Number);
    const reflected = (9 * r) / (r + t),
      transmitted = (9 * t) / (r + t);
    const plate = c.subtype === 'plate';
    const body = plate ? 'M24 45L62 7L66 11L28 49Z' : 'M27 11H59V43H27Z';
    return {
      drawing:
        path(body, glass) +
        light('M3 18H52L34 36H3Z', beam) +
        light(`M${43 - reflected} ${27 + reflected}V1H${43 + reflected}V${27 - reflected}Z`, turn) +
        light(`M${43 - transmitted} ${27 + transmitted}H85V${27 - transmitted}H${43 + transmitted}Z`, beam) +
        path(body) +
        path(plate ? 'M24 45L62 7' : 'M27 43L59 11', 'none', ink, 2),
      value: `${r}R : ${t}T`,
    };
  }

  // All four previews have continuous numerical coverage on this shared axis.
  // Plot the actual samples, not an idealized passband derived from the SKU.
  function filter(part, paint) {
    const samples = part.spectrum.samples.filter(([nm]) => nm >= 350 && nm <= 1100);
    const points = samples.map(
      ([nm, pct]) => `${(5 + (78 * (nm - 350)) / 750).toFixed(2)},${(45 - 0.4 * pct).toFixed(2)}`,
    );
    const line = `M${points.join('L')}`;
    const peak = Math.max(...samples.map(([, pct]) => pct));
    return {
      drawing:
        path('M5 5H83M5 25H83', 'none', '#d5e0e4', 1) +
        light(`${line}L83 45H5Z`, paint) +
        path(line, 'none', ink, 1.2) +
        path('M5 4V45H84M20.6 45V48M41.4 45V48M62.2 45V48', 'none', '#546c7b', 1),
      value: `Peak ${peak.toFixed(1)}%`,
      caption: part.component.attributes?.useful_ranges_nm?.replaceAll('-', '–').replace(', ', ' / '),
    };
  }

  function polarization(part, beam) {
    const plate = part.waveplate;
    const half = plate?.retardation === 'lambda/2';
    const input = plate ? 'M5 32L20 17M5 26V32H11M14 17H20V23' : 'M3 24H21M12 15V33M6 18L18 30M6 30L18 18';
    const output = half
      ? 'M67 17L82 32M73 17H67V23M76 32H82V26'
      : 'M75 13V35M70 18L75 13L80 18M70 30L75 35L80 30';
    return {
      drawing:
        light('M23 18H64V30H23Z', beam) +
        path(input, 'none', ink, 1.8) +
        path('M38 4H48L53 44H43Z', glass) +
        path(plate ? 'M39 14L48 7M43 41L52 34' : 'M41 7L45 41M45 7L49 41', 'none', '#527c90', 1.3) +
        (plate && !half ? circle(75, 24, 9, 'none', ink, 2) : path(output, 'none', ink, 1.9)),
      value: plate ? (half ? 'λ/2' : 'λ/4') : part.component.attributes.extinction_ratio,
    };
  }

  function grating(attrs, beam) {
    const density = attrs.grooves_per_mm;
    const count = Math.round(5 * Math.sqrt(density / 300));
    let teeth = 'M13 39';
    const pitch = 62 / count;
    for (let i = 0; i < count; i++) teeth += `l${pitch * 0.75} -5l${pitch * 0.25} 5`;
    return {
      drawing:
        light('M7 9L14 4L47 34L40 38Z', beam) +
        path('M43 36L33 6M44 36L54 6', 'none', '#9bafb9', 2) +
        light('M40 36L74 4L81 9L46 38Z', beam) +
        path(`${teeth}V46H13Z`, metal),
      value: `${density} g/mm`,
    };
  }

  function prism(c, beam, turn) {
    const a = c.attributes;
    const [lo, hi] = c.wavelength_range_nm;
    switch (c.subtype) {
      case 'right-angle':
        return {
          drawing:
            path('M22 5V45H62Z', glass) +
            light('M3 18H35L45 28H3Z', beam) +
            light('M35 18L45 28V50H35Z', turn) +
            path('M22 5V45H62Z'),
          value: `Leg ${a.leg_mm}`,
        };
      case 'corner-cube':
        return {
          drawing:
            path('M34 3L58 26L34 49Z', glass) +
            light('M7 13H45L53 21H7Z', beam) +
            light('M45 13L53 21V31L45 39Z', turn) +
            light('M7 31H53L45 39H7Z', beam) +
            path('M34 3L58 26L34 49Z') +
            light('M16 12L23 17L16 22Z M20 30L13 35L20 40Z', ink),
          value: `Ø${c.diameter_mm}`,
        };
      case 'equilateral': {
        return {
          drawing:
            path('M18 45L42 4L66 45Z', glass) +
            ribbon(4, 12, 22, 35, 12, 22, hi, lo) +
            ribbon(35, 12, 22, 52, 16, 26, hi, lo) +
            ribbon(52, 16, 26, 84, 20, 47, hi, lo) +
            path('M18 45L42 4L66 45Z'),
          value: `Face ${a.face_mm}`,
        };
      }
      case 'wedge':
        return {
          drawing:
            path('M35 3H43L54 46H35Z', glass) +
            light('M3 16H48V28H3Z', beam) +
            ribbon(48, 16, 28, 84, 25, 37, lo, hi) +
            path('M35 3H43L54 46H35Z'),
          value: `Ø${c.diameter_mm} · ${a.deviation_deg}°`,
        };
    }
  }

  function mechanics(c) {
    const a = c.attributes;
    switch (c.subtype) {
      case 'lens-mount':
        return {
          drawing:
            path('M35 32H53V47H35Z', metal) +
            circle(44, 20, 18, metal) +
            circle(44, 20, 13) +
            path('M41 47V40H47V47M41 44L47 42'),
          value: `Ø${a.optic_diameter_mm}`,
          caption: a.post_thread,
        };
      case 'post':
        return {
          drawing:
            path('M34 13H54V47H34ZM41 13V3H47V13Z', metal) +
            path('M41 7L47 5M41 10L47 8M38 15V45', 'none', '#fff', 1.4) +
            circle(44, 21, 2.5),
          value: `Ø${c.diameter_mm} × ${c.length_mm}`,
          caption: a.stud,
        };
      case 'post-holder':
        return {
          drawing:
            path('M24 8H36V38H52V8H64V47H24Z', metal) +
            path('M52 20H73V26H52ZM73 16H81V30H73Z', ink) +
            path('M30 5H58M36 2V8M52 2V8', 'none', '#557885', 1),
          value: `Bore Ø${a.post_diameter_mm}`,
          caption: a.base_thread,
        };
      case 'translation-stage':
        return {
          drawing:
            path('M14 22H68V34H14ZM19 34H63V40H19ZM10 40H72V47H10Z', metal) +
            path('M68 26H77V30H68ZM77 22H84V34H77Z', ink) +
            path('M13 11H69M20 5L13 11L20 17M62 5L69 11L62 17', 'none', '#007567', 2) +
            circle(22, 28, 2) +
            circle(60, 28, 2),
          value: `${a.axes} ±${a.travel_x_max_mm}`,
          caption: `${c.width_mm} × ${c.length_mm} mm`,
        };
    }
  }

  return function sampleSymbol(part) {
    const c = part.component;
    const coat = part.coating?.bands?.[0];
    if (part.lens)
      return lensSymbol({ specs: part.lens, bands: coat ? [[coat.min_nm, coat.max_nm]] : [] }, part.lens);
    const point = part.waveplate?.design_wavelength_nm ?? c?.attributes?.blaze_wavelength_nm;
    const [lo, hi] = coat ? [coat.min_nm, coat.max_nm] : (c?.wavelength_range_nm ?? [point, point]);
    const left = lo ? gradient(lo, hi, false) : { paint: '#dce6ea', defs: '' };
    const up = part.category === 'filter' ? gradient(350, 1100, true) : lo ? gradient(lo, hi, true) : left;
    const band = lo === hi ? lo : `${lo}–${hi}`;
    const region = lo >= 780 ? 'IR ' : hi < 380 ? 'UV ' : '';
    let result;
    switch (part.category) {
      case 'mirror': {
        const m = part.mirror;
        result = {
          drawing: mirror(m, left.paint, up.paint, lo, hi),
          value: m.roc_mm ? `R ${m.roc_mm}` : `Ø${m.diameter_mm}`,
        };
        break;
      }
      case 'beamsplitter':
        result = splitter(c, left.paint, up.paint);
        break;
      case 'filter':
        result = filter(part, up.paint);
        break;
      case 'waveplate':
      case 'polarizer':
        result = polarization(part, left.paint);
        break;
      case 'grating':
        result = grating(c.attributes, left.paint);
        break;
      case 'prism':
        result = prism(c, left.paint, up.paint);
        break;
      case 'optomechanics':
        result = mechanics(c);
        break;
    }
    if (!result) throw Error(`No preview renderer for ${part.id}`);
    const { drawing, value } = result;
    const caption = result.caption ?? (lo ? `${region}${band} nm` : 'Band —');
    return `<svg viewBox="0 0 88 82" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${esc(value)} · ${esc(caption)}">
      <defs>${left.defs}${up.defs}</defs>${drawing}
      <g font-family="Arial,sans-serif">${label(44, 63, value, Math.min(14, 133 / value.length), true)}${label(44, 78, caption, Math.min(11.5, 149 / caption.length))}</g>
    </svg>`;
  };
})();
