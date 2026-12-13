"""Direct mechanical interfaces for the explorer, stored once for traversal either way."""
from __future__ import annotations

from collections import defaultdict

from . import compatibility, mounting


def _optic_reason(row: dict) -> str:
    bounds = row['constraints']
    sizes = bounds['optic_diameters_mm']
    if sizes:
        accepted = ' or '.join(map(str, sizes))
    else:
        accepted = f"{bounds['optic_diameter_min_mm']}–{bounds['optic_diameter_max_mm']}"
    edge = row['edge_thickness_mm']
    thickness = 'edge thickness unknown' if edge is None else f'edge thickness {edge} mm'
    low, high = bounds['optic_thickness_min_mm'], bounds['optic_thickness_max_mm']
    if low is None and high is None:
        limits = 'limits unknown'
    elif low is None:
        limits = f'maximum {high} mm, minimum unknown'
    elif high is None:
        limits = f'minimum {low} mm, maximum unknown'
    else:
        limits = f'{low}–{high} mm'
    return (f"Lens diameter {row['diameter_mm']} mm; holder accepts {accepted} mm. "
            f"Lens {thickness}; accepted thickness {limits}.")


def _optic_links(optics, holders):
    for holder in holders:
        if not compatibility._holder(holder):
            continue
        attrs = mounting._attrs(holder)
        diameters = set(compatibility._diameters(attrs))
        if not diameters:
            low = compatibility._mm(attrs.get('optic_diameter_min_mm'), allow_zero=True)
            high = compatibility._mm(attrs.get('optic_diameter_max_mm'))
            if low is None or high is None:
                continue
            diameters = {d for d in optics if low <= d <= high}
        for diameter in sorted(diameters):
            for sample, ids in optics.get(diameter, {}).values():
                row = compatibility.check(sample, holder)
                if not row.get('diameter_match') or row['status'] == 'incompatible':
                    continue
                status = 'partial' if row['status'] == 'unknown' else row['status']
                reason = _optic_reason(row)
                for pid in ids:
                    yield pid, holder['id'], status, reason


def _post_links(posts, holders):
    by_diameter = defaultdict(list)
    for post in posts:
        if (d := compatibility._mm(post['component'].get('diameter_mm'))) is not None:
            by_diameter[d].append(post)
    for holder in holders:
        accepted = compatibility._mm(mounting._attrs(holder).get('post_diameter_mm'))
        for post in by_diameter.get(accepted, ()):
            row = mounting._post_diameter(post, holder)
            if row['status'] == 'diameter_match':
                yield post['id'], holder['id'], row['status'], row['reasons'][0]


def _families(part, key):
    labels = mounting._thread_labels(mounting._attrs(part).get(key))
    if not labels <= mounting._THREADS:
        return set()
    return {s.split()[0] for s in labels}


_END_NAMES = {
    'post_thread': 'Holder post thread', 'stud': 'post stud', 'top_thread': 'post top thread',
    'base_thread': 'Post holder base thread', 'post_holder_stud': 'base stud',
    'breadboard_stud': 'Base mounting stud', 'hole_thread': 'breadboard hole',
}


def _thread_reason(row):
    ends = []
    for key, label in row['evidence'].items():
        gender = row['genders'][key]
        if gender not in ('male', 'female'):
            gender = 'gender unknown'
        ends.append(f"{_END_NAMES[key]} {label} ({gender})")
    reason = '; '.join(ends) + '.'
    if any('pitch' in item for item in row['missing']):
        reason += ' Metric pitch missing on at least one side.'
    return reason


def _thread_links(left_parts, right_parts, interface):
    # Only compare reviewed, unambiguous labels within a common family. A
    # designation without pitch is a candidate, not an assumed standard pitch.
    indexes = {}
    for right in right_parts:
        left_key, right_key = mounting._thread_keys(interface, right)
        families = _families(right, right_key)
        if not families:
            continue
        if left_key not in indexes:
            index = indexes[left_key] = defaultdict(list)
            for left in left_parts:
                for family in _families(left, left_key):
                    index[family].append(left)
        candidates = {p['id']: p for family in sorted(families) for p in indexes[left_key][family]}
        for left in candidates.values():
            row = mounting._threads(left, right, left_key, right_key, include_studs=False)
            if row['status'] == 'incompatible':
                continue
            status = 'partial' if row['status'] == 'unknown' else row['status']
            yield left['id'], right['id'], status, _thread_reason(row)


class RelationshipIndex:
    """Collect only the records needed for direct checks as catalog rows stream by."""

    def __init__(self):
        self._optics = defaultdict(dict)
        self._parts = defaultdict(list)

    def add(self, part: dict) -> None:
        role = mounting._role(part)
        if role == 'optic' and part['category'] in compatibility._LENSES:
            # A ball, rod or assembled expander does not supply the conventional
            # lens rim assumed in an edge-thickness check.
            subtype = (part.get('component') or {}).get('subtype', '')
            if subtype in {'ball', 'rod', 'fixed-beam-expander'} or subtype.startswith('grin-'):
                return
            # All supported lenses with the same diameter and edge thickness
            # have identical check results. Keep one sample per pair, plus IDs.
            diameter, edge, _ = compatibility._lens_dimensions(part)
            if diameter is not None:
                _, ids = self._optics[diameter].setdefault(edge, (part, []))
                ids.append(part['id'])
        elif role in mounting._MECHANICS:
            self._parts[role].append(part)

    def build(self) -> dict:
        links, roles, reasons = [], {}, {}
        for a, b in zip(mounting._ROLES, mounting._ROLES[1:]):
            if a == 'optic':
                rows = _optic_links(self._optics, self._parts[b])
            elif a == 'post':
                rows = _post_links(self._parts[a], self._parts[b])
            else:
                rows = _thread_links(self._parts[a], self._parts[b], f'{a}_to_{b}')
            for left, right, status, reason in rows:
                roles[left], roles[right] = a, b
                links.append([left, right, status, reasons.setdefault(reason, len(reasons))])
        return {'roles': roles, 'links': links, 'reasons': list(reasons)}
