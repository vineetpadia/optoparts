'use strict';

// Shared SVG primitives. Coordinates and paint are generated locally. Catalog
// strings may enter text nodes and accessible labels only, via esc().
const symbolKit = (() => {
  let serial = 0;
  const ink = '#15374c',
    glass = '#deedf3',
    metal = '#b4c7d0';
  const path = (d, fill = 'none', stroke = ink, width = 1.5) =>
    `<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${width}" stroke-linejoin="round"/>`;
  const circle = (x, y, r, fill = 'white', stroke = ink, width = 1.5) =>
    `<circle cx="${x}" cy="${y}" r="${r}" stroke="${stroke}" stroke-width="${width}" fill="${fill}"/>`;
  const light = (d, color) => path(d, color, 'none');
  function gradient(lo, hi, horizontal, bands = []) {
    const multi = bands.length > 1;
    if (!multi && (!Number.isFinite(lo) || !Number.isFinite(hi) || lo <= 0 || hi < lo))
      return { paint: '#b7c9d0', defs: '' };
    if (!multi && (lo === hi || hi < 380 || lo >= 780)) return { paint: wavelengthColor(lo), defs: '' };
    const id = `wavelength-${++serial}`;
    // Adjacent stops at the same offset keep a hard boundary between bands.
    const ranges = multi ? bands : [[lo, hi]];
    const stops = ranges
      .map(([a, b], j) => {
        const steps = a === b ? 1 : Math.ceil(40 / ranges.length);
        return Array.from(
          { length: steps + 1 },
          (_, i) =>
            `<stop offset="${(j + i / steps) / ranges.length}" stop-color="${wavelengthColor(a + ((b - a) * i) / steps)}"/>`,
        ).join('');
      })
      .join('');
    return {
      paint: `url(#${id})`,
      defs: `<linearGradient id="${id}" x2="${+horizontal}" y2="${+!horizontal}">${stops}</linearGradient>`,
    };
  }
  return { path, circle, ink, metal, glass, light, gradient };
})();

const componentSymbol = (() => {
  const { path, circle, ink, metal, glass, light, gradient } = symbolKit;
  const positive = (n) => Number.isFinite(n) && n > 0;
  const point = (n) => (positive(n) ? [n, n] : []);
  const interval = (a) => (Array.isArray(a) && a.length === 2 && a.every(positive) && a[0] <= a[1] ? a : []);
  function bandsOf(part) {
    // Do not join disjoint coating bands, swap reversed limits, or paint the
    // design reference of a broadband plate instead of its operating range.
    const coated = part.coating?.bands;
    if (coated?.length) {
      const pairs = coated.map((b) => interval([b.min_nm, b.max_nm])).filter((a) => a.length);
      return pairs.filter(([a, b], i) => pairs.findIndex(([x, y]) => a === x && b === y) === i);
    }
    const s = part.component || part.waveplate;
    const range = interval(s?.wavelength_range_nm);
    return range.length ? [range] : [];
  }
  function size(c) {
    if (positive(c.width_mm) && positive(c.height_mm)) return `${c.width_mm} × ${c.height_mm}`;
    if (positive(c.diameter_mm) && c.outline !== 'rectangular') return `Ø${c.diameter_mm}`;
    return '';
  }
  const label = (y, text, bold) => {
    const size = bold ? Math.min(14, 128 / text.length) : Math.min(11.5, 145 / text.length);
    return `<text x="44" y="${y}" text-anchor="middle" fill="${bold ? ink : '#415d6c'}" font-size="${size}" font-weight="${bold ? 700 : 400}">${esc(text)}</text>`;
  };
  function wrap(result, defs = '', band = '', note = '') {
    if (!result?.drawing || !result.value) return '';
    const { drawing, value, caption = band || 'Band —' } = result;
    if (value.length > 14 || caption.length > 17) return '';
    const title = esc([value, caption, result.note, note].filter(Boolean).join(' · '));
    return `<svg viewBox="0 0 88 82" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${title}">
      <title>${title}</title><defs>${defs}</defs>${drawing}
      <g font-family="Arial,sans-serif">${label(63, value, true)}${label(78, caption, false)}</g>
    </svg>`;
  }

  // Sweep the palette along the two boundary lines of a sloping beam.
  function ribbon(x1, top, bottom, x2, endTop, endBottom, lo, hi, bands = []) {
    let markup = '';
    const count = lo === hi && bands.length < 2 ? 1 : 20;
    for (let i = 0; i < count; i++) {
      const t = i / count;
      const d = `M${x1} ${top + t * (bottom - top)}L${x2} ${endTop + t * (endBottom - endTop)}V${endBottom}L${x1} ${bottom}Z`;
      const pos = t * bands.length;
      const [a, b] = bands.length > 1 ? bands[Math.floor(pos)] : [lo, hi];
      const fraction = bands.length > 1 ? pos % 1 : i / (count - 1 || 1);
      markup += light(d, a ? wavelengthColor(a + (b - a) * fraction) : '#b7c9d0');
    }
    return markup;
  }

  function mirror(part, beam, turn, lo, hi, bands) {
    const m = part.mirror || part.component;
    const shape = m.shape ?? (['plane', 'aluminum-flat'].includes(m.subtype) ? 'flat' : m.subtype);
    if (shape === 'flat')
      return {
        drawing:
          light('M4 20H53L39 34H4Z', beam) +
          light('M39 34V2H53V20Z', turn) +
          path('M32 41L66 7L72 13L38 47Z', metal) +
          path('M32 41L66 7', 'none', ink, 2.6),
        value: size(m),
        note: 'Flat mirror · size in mm · example fold, not rated incidence',
      };
    const roc = m.roc_mm ?? m.attributes?.roc_mm;
    if (!['concave', 'convex'].includes(shape) || !positive(roc)) return null;
    const concave = shape === 'concave';
    const middle = concave ? 77 : 47;
    return {
      drawing:
        ribbon(5, 2, 14, 71, 18, 30, lo, hi, bands) +
        ribbon(71, 18, 30, 5, concave ? 38 : 29, concave ? 43 : 50, lo, hi, bands) +
        path(`M62 3Q${middle} 25 62 47H77V3Z`, metal) +
        path(`M62 3Q${middle} 25 62 47`, 'none', ink, 2.4) +
        light('M16 6L23 12L14 15Z M21 32L14 39L23 41Z', ink),
      value: `R ${roc}`,
      note: `${shape} mirror · radius of curvature magnitude in mm`,
    };
  }

  function splitRatio(a) {
    // Require both sides. Transmission is not necessarily 100% − reflection.
    const raw = a['split_ratio_R:T'] ?? a.ratio_R_T ?? a['R/T'];
    if (raw !== undefined) {
      const match = /^(\d+(?:\.\d+)?)[:/](\d+(?:\.\d+)?)$/.exec(raw);
      return match ? match.slice(1).map(Number) : [];
    }
    const inverse = /^(\d+):(\d+)(?:±\d+%)?$/.exec(a['T/R']);
    if (inverse) return [Number(inverse[2]), Number(inverse[1])];
    for (const [r, t] of [
      ['R_%', 'T_%'],
      ['reflection_%', 'transmission_%'],
      ['reflection_percent', 'transmission_percent'],
    ]) {
      if (positive(a[r]) && positive(a[t])) return [a[r], a[t]];
    }
    return [];
  }
  function splitter(c, beam, turn) {
    const a = c.attributes ?? {};
    const pbs = ['cube-polarizing', 'polarizing-cube'].includes(c.subtype);
    const plate = ['plate', 'plate-elliptical', 'plate-mounted', 'polka-dot', 'dielectric-plate'].includes(
      c.subtype,
    );
    if (
      !plate &&
      !pbs &&
      !['cube', 'cube-nonpolarizing', 'cube-dielectric', 'metallic-cube'].includes(c.subtype)
    )
      return null;
    const [r, t] = splitRatio(a);
    const ratio = !pbs && positive(r) && positive(t) && r + t <= 100;
    const body = plate ? 'M24 45L62 7L66 11L28 49Z' : 'M27 11H59V43H27Z';
    const frame = path(body) + path(plate ? 'M24 45L62 7' : 'M27 43L59 11', 'none', ink, 2);
    if (!ratio) {
      // Paths only: no quantitative widths on polarization-dependent or unspecified splits.
      const dim = size(c);
      if (
        !dim ||
        (!pbs && !['cube', 'cube-nonpolarizing', 'cube-dielectric', 'metallic-cube'].includes(c.subtype))
      )
        return null;
      return {
        drawing:
          path(body, glass) +
          light('M4 23H83V31H4Z', beam) +
          light('M39 23V2H47V23Z', turn) +
          frame +
          (pbs ? circle(54, 6, 2, ink) + path('M67 17H81M77 13L81 17L77 21M71 13L67 17L71 21') : ''),
        value: pbs && positive(c.width_mm) ? `PBS ${c.width_mm}` : dim,
        note: 'Cube dimensions in mm · schematic ports only, no fixed power ratio',
      };
    }
    const reflected = (9 * r) / (r + t),
      transmitted = (9 * t) / (r + t);
    return {
      drawing:
        path(body, glass) +
        light('M3 18H52L34 36H3Z', beam) +
        light(`M${43 - reflected} ${27 + reflected}V1H${43 + reflected}V${27 - reflected}Z`, turn) +
        light(`M${43 - transmitted} ${27 + transmitted}H85V${27 - transmitted}H${43 + transmitted}Z`, beam) +
        frame,
      value: `${r}R : ${t}T`,
      note: 'Nominal reflected (up) to transmitted (right) ratio. Widths are relative, not throughput.',
    };
  }

  function polarization(part, beam) {
    const c = part.component,
      a = c?.attributes ?? {};
    const plate = ['catalog-waveplate', 'waveplate'].includes(part.category);
    let value, note;
    if (plate) {
      const retardation = part.waveplate?.retardation ?? a.retardation;
      const fraction = a.retardance_waves;
      if (['lambda/2', 'λ/2'].includes(retardation) || fraction === 0.5) value = 'λ/2';
      else if (['lambda/4', 'λ/4'].includes(retardation) || fraction === 0.25) value = 'λ/4';
      else return null;
      note = 'Example state for linear input at 45° to the fast axis';
    } else {
      if (!['linear-film', 'linear-glass', 'nanoparticle', 'wire-grid', 'thin-film'].includes(c?.subtype))
        return null;
      // Do not discard conditions or wavelength qualifiers from an extinction ratio.
      const ratio = a.extinction_ratio;
      if (typeof ratio === 'string' && /^[<>≥≤]?[\d,]+:1$/.test(ratio)) {
        value = ratio;
        note = 'Listed extinction ratio';
      } else {
        value = size(c);
        note = 'Linear polarizer · dimensions in mm';
      }
    }
    const input = plate ? 'M5 32L20 17M5 26V32H11M14 17H20V23' : 'M3 24H21M12 15V33M6 18L18 30M6 30L18 18';
    const output = plate
      ? 'M67 17L82 32M73 17H67V23M76 32H82V26'
      : 'M75 13V35M70 18L75 13L80 18M70 30L75 35L80 30';
    return {
      drawing:
        light('M23 18H64V30H23Z', beam) +
        path(input, 'none', ink, 1.8) +
        path('M38 4H48L53 44H43Z', glass) +
        path(plate ? 'M39 14L48 7M43 41L52 34' : 'M41 7L45 41M45 7L49 41', 'none', '#527c90', 1.3) +
        (value === 'λ/4' ? circle(75, 24, 9, 'none', ink, 2) : path(output, 'none', ink, 1.9)),
      value,
      note,
    };
  }

  function grating(c, beam) {
    const density = c.attributes?.grooves_per_mm;
    if (!positive(density)) return null;
    const count = Math.max(2, Math.min(18, Math.round(5 * Math.sqrt(density / 300))));
    const value = `${density} g/mm`;
    if (['ruled', 'reflective-ruled', 'echelle', 'laser-grating'].includes(c.subtype)) {
      let teeth = 'M13 39';
      const pitch = 62 / count;
      for (let i = 0; i < count; i++) teeth += `l${pitch * 0.75} -5l${pitch * 0.25} 5`;
      return {
        drawing:
          light('M7 9L14 4L47 34L40 38Z', beam) +
          path('M43 36L33 6M44 36L54 6', 'none', '#9bafb9', 2) +
          light('M40 36L74 4L81 9L46 38Z', beam) +
          path(`${teeth}V46H13Z`, metal),
        value,
      };
    }
    // A line pattern instead of a reflective sawtooth when the surface profile
    // is unspecified. Only show transmitted orders on transmission gratings.
    let ticks = '';
    for (let i = 0; i < count; i++) ticks += `M${25 + (i * 38) / (count - 1)} 7V43`;
    const transmission = c.subtype === 'transmission';
    return {
      drawing:
        path('M21 4H67V46H21Z', glass) +
        path(ticks, 'none', ink, 1.2) +
        (transmission
          ? light('M2 20H44V30H2Z', beam) + path('M85 7L44 25H85M44 25L85 43', 'none', ink, 2)
          : ''),
      value,
    };
  }

  function prism(c, beam, turn, lo, hi) {
    const a = c.attributes ?? {};
    switch (c.subtype) {
      case 'right-angle':
        return {
          drawing:
            path('M22 5V45H62Z', glass) +
            light('M3 18H35L45 28H3Z', beam) +
            light('M35 18L45 28V50H35Z', turn) +
            path('M22 5V45H62Z'),
          value: positive(a.leg_mm) ? `Leg ${a.leg_mm}` : size(c),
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
          value: size(c),
        };
      case 'equilateral':
        return {
          drawing:
            path('M18 45L42 4L66 45Z', glass) +
            ribbon(4, 12, 22, 35, 12, 22, hi, lo) +
            ribbon(35, 12, 22, 52, 16, 26, hi, lo) +
            ribbon(52, 16, 26, 84, 20, 47, hi, lo) +
            path('M18 45L42 4L66 45Z'),
          value: positive(a.face_mm) ? `Face ${a.face_mm}` : positive(c.length_mm) ? `L ${c.length_mm}` : '',
        };
      case 'precision-wedge':
      case 'wedge': {
        if (!positive(c.diameter_mm)) return null;
        const angle = positive(a.deviation_deg) ? ` · ${a.deviation_deg}°` : '';
        return {
          drawing:
            path('M35 3H43L54 46H35Z', glass) +
            light('M3 16H48V28H3Z', beam) +
            ribbon(48, 16, 28, 84, 25, 37, lo, hi) +
            path('M35 3H43L54 46H35Z'),
          value: `Ø${c.diameter_mm}${angle}`,
          note: angle
            ? `Listed deviation${positive(a.deviation_wavelength_nm) ? ` at ${a.deviation_wavelength_nm} nm` : ''}, not wedge angle`
            : '',
        };
      }
    }
  }

  // Use full detail records for both gallery and catalog; a missing field
  // never licenses a fabricated quantity or a guessed optical configuration.
  return function componentSymbol(part, row) {
    if (!part) return '';
    const c = part.component;
    if (!c && !part.waveplate && !part.lens && !part.mirror) return '';
    if (part.category === 'filter') return wrap(filterSymbol(part, symbolKit));
    if (part.category === 'optomechanics') return wrap(mechanicsSymbol(c, symbolKit));
    const bands = bandsOf(part);
    if (part.lens || part.category === 'catalog-lens') {
      return lensSymbol(row ?? { subtype: c?.subtype, specs: part.lens ?? c, bands }, part.lens);
    }
    const blaze = c?.attributes?.blaze_wavelength_nm;
    const design = part.waveplate?.design_wavelength_nm;
    const center = c?.center_wavelength_nm;
    const type = part.category;
    let range = bands.length === 1 ? bands[0] : [];
    let source = 'Listed band';
    if (type === 'grating' && positive(blaze)) {
      range = point(blaze);
      source = 'Blaze wavelength';
    } else if (
      !bands.length &&
      type === 'waveplate' &&
      !part.waveplate?.wavelength_range_nm &&
      !String(part.checks?.design_wavelength_nm).includes('midpoint')
    ) {
      range = point(design);
      source = 'Design wavelength';
    } else if (
      !bands.length &&
      !part.coating?.bands?.length &&
      !c?.wavelength_range_nm &&
      type !== 'grating'
    ) {
      range = point(center);
      source = 'Center wavelength';
    }
    const [lo, hi] = range;
    const stack = lo ? [] : bands;
    const left = gradient(lo, hi, false, stack),
      up = gradient(lo, hi, true, stack);
    let result;
    switch (type) {
      case 'catalog-mirror':
      case 'mirror':
        result = mirror(part, left.paint, up.paint, lo, hi, stack);
        break;
      case 'beamsplitter':
        result = splitter(c, left.paint, up.paint);
        break;
      case 'catalog-waveplate':
      case 'waveplate':
      case 'polarizer':
        result = polarization(part, left.paint);
        break;
      case 'grating':
        result = grating(c, left.paint);
        break;
      case 'prism':
        result = prism(c, left.paint, up.paint, lo, hi);
        break;
      default:
        result = instrumentSymbol(part, left.paint, symbolKit, { size, positive });
    }
    const region = lo >= 780 ? 'IR ' : hi < 380 ? 'UV ' : '';
    const multiple = bands.length > 1;
    const caption = lo
      ? `${region}${lo === hi ? lo : `${lo}–${hi}`} nm`
      : multiple
        ? `${bands.length} bands`
        : 'Band —';
    const evidence = lo
      ? source
      : multiple
        ? `Listed: ${bands.map(([a, b]) => (a === b ? a : `${a}–${b}`)).join(', ')} nm; check conditions`
        : 'No single listed wavelength';
    if (!result) return '';
    const defs = [left, up]
      .filter(({ paint }) => result.drawing.includes(paint))
      .map((g) => g.defs)
      .join('');
    return wrap(result, defs, caption, `${evidence}. Schematic only; UV/IR use false color.`);
  };
})();
