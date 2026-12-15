'use strict';

const filterSymbol = (part, { path, light, gradient }) => {
  if (part?.category !== 'filter') return null;
  const c = part.component ?? {};
  const a = c.attributes ?? {};
  const positive = (n) => Number.isFinite(n) && n > 0;
  const percent = (n) => Number.isFinite(n) && n >= 0 && n <= 100;
  const range = c.wavelength_range_nm;
  const band =
    Array.isArray(range) && range.length === 2 && range.every(positive) && range[0] < range[1]
      ? `${range[0]}–${range[1]} nm`
      : '';

  function curve(s) {
    const rows = s.samples;
    const estimate = s.kind === 'digitized_catalog_plot';
    if (!estimate && s.kind !== 'vendor_reference_curve') return null;
    if (s.part_id && s.part_id !== part.id) return null;
    if (s.columns?.[0] !== 'wavelength_nm' || s.columns[1] !== 'transmission_percent') return null;
    if (!Array.isArray(rows) || rows.length < 2) return null;
    const steps = [];
    for (const [i, row] of rows.entries()) {
      if (!Array.isArray(row) || !positive(row[0]) || !Number.isFinite(row[1])) return null;
      if (i) {
        const step = row[0] - rows[i - 1][0];
        if (step <= 0) return null;
        steps.push(step);
      }
    }
    // Don't bridge missing plot columns or draw out-of-scale readings as 0 or 100%.
    steps.sort((a, b) => a - b);
    const gap = 1.5 * steps[Math.floor((steps.length - 1) / 2)];
    const lo = rows[0][0],
      hi = rows.at(-1)[0];
    if (!Number.isFinite((hi - lo) * 40)) return null;
    const x = (nm) => (5 + 78 * ((nm - lo) / (hi - lo))).toFixed(2);
    let peak = -1,
      omitted = false,
      line = '',
      area = '';
    for (let i = 0; i < rows.length;) {
      const start = i++;
      if (!percent(rows[start][1])) {
        omitted = true;
        continue;
      }
      while (i < rows.length && percent(rows[i][1]) && rows[i][0] - rows[i - 1][0] <= gap) i++;
      if (i === start + 1) {
        omitted = true;
        continue;
      }
      const points = rows.slice(start, i).map(([nm, pct]) => {
        peak = Math.max(peak, pct);
        return `${x(nm)},${(45 - 0.4 * pct).toFixed(2)}`;
      });
      const segment = `M${points.join('L')}`;
      line += segment;
      area += `${segment}L${+x(rows[i - 1][0])} 45H${+x(rows[start][0])}Z`;
    }
    if (!line) return null;
    // Keep objectBoundingBox gradient aligned even when end samples are omitted.
    if (omitted) area += 'M5 45H83';
    const { paint, defs } = gradient(lo, hi, true);
    const domain = `${lo}–${hi} nm`;
    const useful = a.useful_ranges_nm;
    let caption = domain;
    if (!estimate && part.vendor === 'midopt') {
      if (typeof useful === 'string' && /^\d+-\d+(, \d+-\d+)?$/.test(useful)) {
        const intervals = useful.split(', ').map((pair) => pair.split('-').map(Number));
        if (intervals.every(([from, to]) => lo <= from && from < to && to <= hi))
          caption = useful.replaceAll('-', '–').replace(', ', ' / ');
      } else if (band && range[0] >= lo && range[1] <= hi) caption = band;
    }
    return {
      drawing:
        `<defs>${defs}</defs>` +
        path('M5 5H83M5 25H83', 'none', '#d5e0e4', 1) +
        light(area, paint) +
        path(line, 'none', '#15374c', 1.2) +
        path('M5 4V45H84M20.6 45V48M41.4 45V48M62.2 45V48', 'none', '#546c7b', 1),
      value: `${estimate ? 'Est.' : omitted ? 'Max*' : 'Peak'} ${peak.toFixed(1)}%`,
      caption: caption.length <= 17 ? caption : `${lo}–${hi}`.length <= 16 ? `${lo}–${hi}` : 'Sample span',
      note:
        `${estimate ? 'Digitized plot estimate' : 'Vendor reference curve'}, ${domain}, 0–100% transmission. ` +
        `Peak of displayed samples only; not guaranteed.${omitted ? ' *Out-of-range or isolated readings omitted.' : ''}` +
        (caption !== domain ? ` Listed range: ${caption}${caption.endsWith('nm') ? '' : ' nm'}.` : ''),
    };
  }

  const plot = part.spectrum && curve(part.spectrum);
  if (plot) return plot;

  // Schematic badges, not transfer functions. The accent denotes a listed wavelength,
  // never a passband derived from a width, part number, or generic wavelength range.
  const type = c.subtype;
  const center = c.center_wavelength_nm,
    cut = c.cut_wavelength_nm;
  const laser = a.nominal_laser_nm ?? a.laser_wavelength_nm;
  const glyphs = {
    bandpass: 'M26 18L33 25L26 32M62 18L55 25L62 32M44 13V37',
    notch: 'M35 16L53 34M35 34L53 16',
    longpass: 'M30 14V36M37 25H59L51 17M59 25L51 33',
    shortpass: 'M58 14V36M51 25H29L37 17M29 25L37 33',
    dichroic: 'M26 31H44L55 15M44 31H62',
    'colored-glass': 'M33 34L42 16M46 34L55 16',
    'laser-line': 'M27 25H61M44 14V36',
  };
  function plate(glyph, value, caption, nm) {
    if (value.length > 12 || caption.length > 16) return null;
    const accent = nm ? gradient(nm, nm, true).paint : '#617887';
    return {
      drawing:
        path('M18 9L24 4H75V36L69 42H18Z', accent) +
        path('M18 9H69V42H18Z', '#deedf3') +
        path(glyph, 'none', '#15374c', 2.5),
      value,
      caption,
      note: `Schematic ${type} filter. Catalog specifications only, not a transmission curve.`,
    };
  }
  if (['neutral-density', 'ND-metallic', 'ND-reflective', 'ND-absorptive', 'nd-absorptive'].includes(type)) {
    const nd = 'M28 34L37 16M39 34L48 16M50 34L59 16';
    if (Number.isFinite(c.optical_density) && c.optical_density >= 0)
      return plate(nd, `OD ${c.optical_density}`, band || 'Neutral density');
    if (percent(a['transmission_%']) && positive(a.test_wavelength_nm))
      return plate(nd, `T ${a['transmission_%']}%`, `At ${a.test_wavelength_nm} nm`);
    if (percent(a['average_transmission_%']) && band)
      return plate(nd, `Avg ${a['average_transmission_%']}%`, band);
  }
  if (typeof type !== 'string' || !Object.hasOwn(glyphs, type)) return null;
  const glyph = glyphs[type];
  if (['bandpass', 'notch', 'colored-glass'].includes(type) && positive(center)) {
    const width = c.bandwidth_nm ?? a.nominal_bandwidth_nm;
    const value = `CWL ${center} nm`;
    const caption = positive(width) ? `BW ${width} nm` : 'Center (nm)';
    return plate(glyph, value.length <= 12 ? value : `CWL ${center}`, caption, center);
  }
  if (['longpass', 'shortpass', 'dichroic', 'colored-glass', 'notch'].includes(type) && positive(cut))
    return plate(glyph, `${cut} nm`, 'Cut wavelength', cut);
  if (positive(laser)) return plate(glyph, `${laser} nm`, 'Laser line', laser);
  return null;
};
