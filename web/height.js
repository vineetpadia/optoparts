// Geometry screen only. Use decimal integers so e.g. 12.7 at the screw axis
// cannot round into the strict interior when adding and subtracting lengths.
function heightScreen(parts, target, lift) {
  let postTop = null,
    insertion = null,
    assumption = '';
  const result = (status, text) => ({
    status,
    postTop,
    insertion,
    text:
      assumption + text + ' Geometry only; insertion range, clamping, safety, travel and fit are unverified.',
  });
  const positive = (n) => Number.isFinite(n) && n > 0;
  if (!positive(target)) return result('unknown', 'Enter a positive beam height in mm above the board.');
  const bases = [
    'base',
    'base-plate',
    'mount-base',
    'base-mount',
    'magnetic-base',
    'kinematic-base',
    'table-clamp',
  ];
  if (
    !Array.isArray(parts) ||
    ![4, 5].includes(parts.length) ||
    !parts[0] ||
    (parts[0].category && !['lens', 'catalog-lens', 'asphere'].includes(parts[0].category)) ||
    (parts.length === 5 && (!parts[4] || (parts[4].subtype && !bases.includes(parts[4].subtype))))
  ) {
    return result('unknown', 'Select a lens, mount, post and post holder, optionally followed by a base.');
  }
  const [, mount, post, holder] = parts;
  const m = mount?.specs || {},
    h = holder?.specs || {};
  // post_axis_from_face_mm identifies the reviewed drawing, not the vertical offset.
  let offsetHeight = m.centerline_height_mm;
  if (mount?.axisDatum === 'D from M6 mounting face only') {
    offsetHeight =
      post?.stud === 'M6 x 1'
        ? m.optical_axis_height_mm
        : post?.stud === '1/4-20'
          ? m.inch_face_axis_height_mm
          : null;
    if (!positive(offsetHeight))
      return result('unknown', 'No documented axis height for this mounting face.');
    assumption = `Using the ${post.stud} mounting face. `;
  } else if (
    !['edmund:13-787', 'edmund:13-788', 'edmund:13-789', 'edmund:13-790'].includes(mount?.id) ||
    !positive(m.post_axis_from_face_mm) ||
    !positive(m.centerline_height_mm) ||
    (m.optical_axis_height_mm != null && m.optical_axis_height_mm !== m.centerline_height_mm)
  ) {
    return result('unknown', 'Need a reviewed mounting flat and centerline for this holder.');
  }

  // Convert each finite decimal to a common power of ten, including exponent notation.
  const values = [
    target,
    offsetHeight,
    lift,
    post?.specs?.length_mm,
    h.length_mm,
    h.post_hole_depth_mm,
    h.locking_screw_axis_from_top_mm,
    h.bore_floor_thickness_mm,
  ];
  const decimals = values.map((n) => {
    const [digits, exponent = '0'] = String(Number.isFinite(n) ? n : 0).split('e');
    const [whole, fraction = ''] = digits.split('.');
    return [BigInt(whole + fraction), Number(exponent) - fraction.length];
  });
  const scale = Math.min(...decimals.map(([, power]) => power));
  const mm = (n) => Number(`${n}e${scale}`);
  const [beam, offset, rise, length, body, depth, axis, floor] = decimals.map(
    ([n, power]) => n * 10n ** BigInt(power - scale),
  );
  const top = beam - offset;
  postTop = mm(top);
  assumption += `If the mounting flat seats directly on the post, required post top above board = ${target} − ${offsetHeight} = ${postTop} mm. `;
  if (!Number.isFinite(lift) || lift < 0) {
    return result(
      'unknown',
      'Enter the nonnegative lift from board to post-holder bottom; base thickness does not establish it.',
    );
  }
  if (
    typeof post?.id !== 'string' ||
    !post.id.startsWith('edmund:') ||
    post.subtype !== 'post' ||
    typeof holder?.id !== 'string' ||
    !holder.id.startsWith('edmund:') ||
    holder.subtype !== 'post-holder'
  ) {
    return result('unknown', 'Need a reviewed Edmund post and post holder.');
  }
  const missing = [
    'post length',
    'post-holder length',
    'bore depth',
    'locking screw axis below rim',
    'floor thickness',
  ].filter((_, i) => !positive(values[i + 3]));
  if (missing.length) return result('unknown', `Missing or invalid: ${missing.join(', ')}.`);
  if (depth + floor !== body || axis >= depth) {
    return result('unknown', 'Inconsistent bore depth, floor, locking axis or holder length.');
  }
  const down = rise + body + length - top;
  if (!Number.isFinite(mm(down))) return result('unknown', 'Dimensions exceed numeric limits.');
  insertion = mm(down);
  assumption +=
    `Required insertion down from rim = lift ${lift} + holder ${mm(body)} + post ${mm(length)} − post top ${postTop} = ${insertion} mm. ` +
    `Must pass the locking screw axis (${mm(axis)} mm) but stay short of bore depth (${mm(depth)} mm) and post length (${mm(length)} mm). `;
  if (down <= axis) return result('conflict', 'Too shallow: at or above locking screw axis.');
  if (down >= depth || down >= length)
    return result('conflict', 'Too deep: reaches or exceeds bore depth or post length.');
  return result('conditional', 'Strictly inside these bounds only under the stated assumptions.');
}
