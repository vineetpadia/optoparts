'use strict';

function mechanicsSymbol(c, { path, circle, ink, metal }) {
  const a = c?.attributes ?? {};
  const positive = (n) => Number.isFinite(n) && n > 0;
  const thread = (s) =>
    typeof s === 'string' &&
    s.length <= 16 &&
    s.split(' & ').every((t) => /^(?:M\d+(?: x \d+(?:\.\d+)?)?|(?:\d+\/)?\d+-\d+)$/.test(t));

  function symbol(drawing, value, caption, detail) {
    if (value.length > 12 || caption.length > 16) return null;
    return { drawing, value, caption, note: `Schematic. ${detail} No fit implied.` };
  }

  // Distinguish listed scalar travel from signed limits. A lone maximum
  // establishes neither the other endpoint nor the total stroke.
  function travel(raw) {
    if (positive(raw)) return String(raw);
    if (typeof raw !== 'string') return null;
    const match = /^(±|0 to )?(\d+(?:\.\d+)?)$/.exec(raw);
    return match && positive(Number(match[2])) ? raw.replace(' to ', '–') : null;
  }

  function stage() {
    const axes = typeof a.axes === 'string' ? a.axes.toUpperCase().replace(/[, -]/g, '') : '';
    const listed = /^(X|Y|Z|XY|XZ|YZ|XYZ)$/.test(axes) ? axes : '';
    const limits = [];
    for (const axis of ['x', 'y', 'z']) {
      const key = `travel_${axis}`;
      const lo = a[`${key}_min_mm`],
        hi = a[`${key}_max_mm`];
      let amount;
      if (lo != null || hi != null) {
        if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo >= hi) return null;
        amount = lo === -hi ? `±${hi}` : `${lo}…${hi}`;
      } else {
        amount = travel(a[`${key}_mm`]);
      }
      if (!amount) continue;
      if (listed && !listed.includes(axis.toUpperCase())) return null;
      limits.push({ axis: axis.toUpperCase(), amount });
    }
    let value,
      caption = 'Travel (mm)',
      detail = 'Listed travel in mm.';
    if (limits.length) {
      const same = limits.every((entry) => entry.amount === limits[0].amount);
      const label = same ? limits.map((entry) => entry.axis).join('') : limits[0].axis;
      value = `${label} ${limits[0].amount}`;
      detail = `Travel in mm for ${label} only.`;
    } else {
      const raw = a.travel_mm ?? a.travel_range_mm ?? a['travel range (mm)'];
      const amount = positive(a.travel_plus_minus_mm) ? `±${a.travel_plus_minus_mm}` : travel(raw);
      if (!amount) return null;
      // Keep the axis list separate: one travel figure need not apply to each axis.
      value = `${amount} mm`;
      caption = listed ? `${listed} travel` : 'Travel';
    }
    return symbol(
      path('M14 22H68V34H14ZM19 34H63V40H19ZM10 40H72V47H10Z', metal) +
        path('M68 26H77V30H68ZM77 22H84V34H77Z', ink) +
        path('M13 11H69M20 5L13 11L20 17M62 5L69 11L62 17', 'none', '#007567', 2) +
        circle(22, 28, 2) +
        circle(60, 28, 2),
      value,
      caption,
      `${detail} Arrow illustrates motion, not orientation.`,
    );
  }

  switch (c?.subtype) {
    case 'lens-mount':
    case 'fixed-lens-holder':
    case 'adjustable-lens-holder':
    case 'two-axis-lens-holder':
    case 'mini-lens-holder':
    case 'large-lens-holder':
    case 'optic-mount':
    case 'mirror-mount':
    case 'polarizer-mount': {
      const d = a.optic_diameter_mm;
      // Slash-separated alternatives are catalog labels, not a continuous range.
      if (
        !positive(d) &&
        !(
          typeof d === 'string' &&
          /^\d+(?:\.\d+)?\/\d+(?:\.\d+)?$/.test(d) &&
          d.split('/').every((n) => positive(Number(n)))
        )
      )
        return null;
      const post = thread(a.post_thread);
      return symbol(
        (post ? path('M35 32H53V47H35Z', metal) : '') +
          circle(44, 20, 18, metal) +
          circle(44, 20, 13) +
          (post && a.post_thread_gender === 'female' ? path('M41 47V40H47V47M41 44L47 42') : ''),
        `Ø${d}`,
        post ? a.post_thread : 'Optic (mm)',
        `Accepted optic diameter in mm, not body diameter.${post ? ' Caption: post thread.' : ''}`,
      );
    }
    case 'post':
    case 'pillar-post':
    case 'cage-rod': {
      if (!positive(c.diameter_mm)) return null;
      const stud = thread(a.stud) && a.stud_preinstalled === true && a.stud_gender === 'male';
      const length = positive(c.length_mm);
      const size = `Ø${c.diameter_mm}${length ? ` × ${c.length_mm}` : ' mm'}`;
      return symbol(
        path(`M34 13H54V47H34Z${stud ? 'M41 13V3H47V13Z' : ''}`, metal) +
          path(`${stud ? 'M41 7L47 5M41 10L47 8' : ''}M38 15V45`, 'none', '#fff', 1.4) +
          (stud ? circle(44, 21, 2.5) : ''),
        size.length > 12 ? size.replace(' × ', '×') : size,
        stud
          ? a.stud
          : length
            ? 'Ø × length (mm)'
            : positive(c.height_mm)
              ? `Height ${c.height_mm} mm`
              : 'Body diameter',
        `Body diameter${length ? ' × length' : ''} in mm.${stud ? ' Caption: preinstalled stud.' : ''}`,
      );
    }
    case 'post-holder': {
      if (!positive(a.post_diameter_mm)) return null;
      const base = thread(a.base_thread);
      return symbol(
        path('M24 8H36V38H52V8H64V47H24Z', metal) +
          (a.locking_screw_included === true ? path('M52 20H73V26H52ZM73 16H81V30H73Z', ink) : '') +
          path('M30 5H58M36 2V8M52 2V8', 'none', '#557885', 1),
        `Post Ø${a.post_diameter_mm}`,
        base ? a.base_thread : 'Accepted (mm)',
        `Accepted post diameter in mm, not body diameter.${base ? ' Caption: base thread.' : ''}`,
      );
    }
    case 'translation-stage':
    case 'motorized-translation-stage':
    case 'linear-stage':
    case 'vertical-stage':
    case 'xy-stage':
    case 'xz-stage':
    case 'yz-stage':
    case 'xyz-stage':
      return stage();
    default:
      return null;
  }
}
