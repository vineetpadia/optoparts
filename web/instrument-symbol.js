'use strict';

// Schematic sections for parts without a spherical prescription. Dashed lens
// contours deliberately do not imply measured sag or a known optical assembly.
function instrumentSymbol(part, beam, { path, light, circle, ink, glass, metal }, { size, positive }) {
  const c = part.component;
  if (!c) return null;
  const a = c.attributes ?? {};
  const f = c.efl_mm;
  const mag = a.magnification_x ?? a.magnification;
  const na = a.numerical_aperture ?? a.NA;
  const outline = (d) => `<g stroke-dasharray="4 1.5">${path(d, glass)}</g>`;
  const imaging = part.category === 'imaging-lens';
  switch (part.category) {
    case 'window': {
      // A parallel plate is not an appropriate symbol for a wedged window,
      // diffuser, shear plate or curved substrate.
      if (
        ![
          'flat-window',
          'IR-window',
          'flat',
          'plain',
          'round',
          'precision-window',
          'parallel',
          'laser-window',
          'window',
          'square',
          'rectangular',
          'plane-plate',
          'precision-thin-window',
          'plane-parallel',
          'UV-window',
          'AR-coated',
          'flat-parallel',
          'rectangular-window',
          'protective-window',
          'protective',
          'infrared',
          'ibs-ar',
        ].includes(c.subtype)
      )
        return null;
      const t = c.thickness_mm;
      const d = c.diameter_mm;
      const width = size(c);
      if (!width || !positive(t)) return null;
      const half = Math.min(15, Math.max(2, (22 * t) / (positive(c.height_mm) ? c.height_mm : d)));
      const value = positive(d) && !c.width_mm ? `Ø${d} × ${t}` : width;
      return {
        drawing: light('M4 15H84V35H4Z', beam) + path(`M${44 - half} 3H${44 + half}V47H${44 - half}Z`, glass),
        value,
        note: `Window · ${width} mm · thickness ${t} mm. Thin edges exaggerated.`,
      };
    }
    case 'asphere':
    case 'cylindrical-lens': {
      if (!Number.isFinite(f) || f === 0 || ['rod', 'powell'].includes(c.subtype)) return null;
      const cyl = part.category === 'cylindrical-lens';
      const signed = `${f < 0 ? '−' : '+'}${Math.abs(f)}`;
      const power = positive(c.diameter_mm) ? Math.tanh((2 * c.diameter_mm) / f) : 0.6 * Math.sign(f);
      const drawing = cyl
        ? // Orthogonal sections: refracting plane above, unpowered plane below.
          light(`M4 8H44L84 ${8 + 6 * power}V${20 - 6 * power}L44 20H4Z`, beam) +
          outline(f < 0 ? 'M35 3H52Q41 14 52 25H35Z' : 'M38 3Q63 14 38 25Z') +
          light('M4 32H84V44H4Z', beam) +
          outline('M38 28H48V48H38Z')
        : light(`M4 14H44L84 ${14 + 11 * power}V${36 - 11 * power}L44 36H4Z`, beam) +
          outline('M38 3H42C54 8 56 17 56 25S54 42 42 47H38Z');
      const transverse = c.width_mm ?? c.height_mm;
      const extra =
        !cyl && positive(na)
          ? `NA ${na}`
          : size(c) ||
            (cyl && positive(transverse) && positive(c.length_mm) ? `${transverse}×${c.length_mm}` : '');
      return {
        drawing,
        value: extra && extra.length + signed.length <= 11 ? `${extra} · ${signed}` : `f ${signed} mm`,
        note: `Schematic ${cyl ? 'cylindrical lens, two orthogonal sections' : 'asphere'}. Signed EFL ${f} mm. Not a prescription.`,
      };
    }
    case 'objective':
    case 'imaging-lens': {
      if (!positive(mag) && !positive(f)) return null;
      const value = positive(mag) ? `${mag}×` : `f ${f} mm`;
      const aperture = positive(na) ? `NA ${na}` : positive(a.f_number) ? `f/${a.f_number}` : '';
      const mount = typeof a.mount === 'string' && a.mount.length <= 15 ? a.mount : '';
      const barrel = imaging ? 'M17 5H31V8H59V12H70V38H59V42H31V45H17Z' : 'M14 6H54L66 15H72V35H66L54 44H14Z';
      return {
        drawing:
          light('M3 11H18V39H3Z M67 13L85 25L67 37Z', beam) +
          path(barrel, metal) +
          path(
            imaging
              ? 'M23 5V45M31 8V42M48 8V42M52 8V42M56 8V42M65 12V38'
              : 'M18 6V44M22 6V44M32 6V44M52 6V44M65 15V35',
          ) +
          path('M34 7H46V43H34Z', ink),
        value,
        caption: aperture || mount || undefined,
        note: 'Schematic barrel. Fixed magnification or EFL; not a field-of-view calculation.',
      };
    }
    case 'detector': {
      const x = a.effective_pixels_horizontal,
        y = a.effective_pixels_vertical;
      const pixels = Number.isInteger(x) && Number.isInteger(y) && x > 0 && y > 0;
      const area = size({
        diameter_mm: a.photosensitive_diameter_mm,
        width_mm: a.photosensitive_width_mm,
        height_mm: a.photosensitive_height_mm,
      });
      if (!pixels && !area) return null;
      const material = typeof c.material === 'string' && c.material.length <= 12 ? c.material : '';
      const grid = 'M33 9V41M44 9V41M55 9V41' + (y > 1 ? 'M22 17H66M22 25H66M22 33H66' : '');
      return {
        drawing: pixels
          ? path('M17 4H71V46H17Z', metal) + path('M22 9H66V41H22Z', glass) + path(grid, 'none', ink, 1)
          : light('M5 14H48V36H5Z', beam) +
            path('M48 5H63V45H48Z', metal) +
            path('M44 11H49V39H44Z', ink) +
            path('M63 16H80M63 34H80'),
        value: pixels ? `${x} × ${y}` : area,
        caption: pixels ? 'Effective pixels' : c.wavelength_range_nm ? undefined : material || 'Active area',
        note: pixels
          ? 'Effective pixel counts. Grid is symbolic.'
          : 'Photosensitive dimensions (mm), not package dimensions.',
      };
    }
    case 'fiber-collimator': {
      if (!positive(f) && !positive(a.fiber_na)) return null;
      return {
        drawing:
          path('M3 23H21V27H3Z', metal) +
          light('M20 25L45 11H85V39H45Z', beam) +
          path('M16 18H29V32H16Z', metal) +
          outline('M40 6Q58 25 40 44Z'),
        value: positive(f) ? `f ${f} mm` : `Fiber NA ${a.fiber_na}`,
        note: 'Schematic collimator. No output beam size implied.',
      };
    }
    case 'oap-mirror': {
      const angle = a.off_axis_angle_deg ?? a.angle_deg;
      if (!positive(angle) || angle > 90 || !positive(a.parent_focal_length_mm)) return null;
      // Keep the mirror symbolic and distinguish parent from reflected EFL.
      const theta = (angle * Math.PI) / 180;
      const tip = `${60 - 28 * Math.cos(theta)} ${31 - 28 * Math.sin(theta)}`;
      const shift = 7 * Math.tan(theta / 2);
      const face = `<g transform="translate(60 31) rotate(${angle / 2})">${path('M-4 -17Q4 0 -4 17H3Q11 0 3 -17Z', metal)}</g>`;
      return {
        drawing:
          light(`M4 24H${60 + shift}L${60 - shift} 38H4Z`, beam) +
          light(`M${60 + shift} 24L${tip}L${60 - shift} 38Z`, beam) +
          face,
        value: `${angle}° OAP`,
        caption: positive(f) ? `EFL ${f} mm` : `Parent ${a.parent_focal_length_mm} mm`,
        note: 'Off-axis angle and catalog focal length. Schematic section.',
      };
    }
    default:
      return null;
  }
}
