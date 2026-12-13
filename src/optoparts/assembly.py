"""Draft multi-station mounting paths from direct catalog evidence, not verified fits."""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from functools import cache
from heapq import nsmallest

from . import bom, compatibility, mounting, relationships, store


def _aperture(optic, holder):
    lens = optic.get('lens') or optic.get('component') or {}
    clear = compatibility._mm(lens.get('clear_aperture_mm'))
    opening = compatibility._mm(holder['component'].get('clear_aperture_mm'))
    status = 'unknown' if None in (clear, opening) else (
        'clipping_risk' if opening < clear else 'no_nominal_reduction')
    return {'optic_clear_aperture_mm': clear, 'holder_clear_aperture_mm': opening,
            'status': status, 'limits': 'Compare listed openings only; check beam footprint, alignment and retainer.'}


def _height(holder, target, include_base, post):
    height = mounting._height([holder, post], ['holder', 'post'], target)
    if target is not None:
        offsets = set(height['evidence'].get(holder['id'], {}).values())
        required = offset = None
        if len(offsets) == 1:
            offset = offsets.pop()
            required = float(Decimal(str(target)) - Decimal(str(offset)))
            if required <= 0:
                height['reasons'].append('Nonpositive required post-top height under this assumption.')
        elif offsets:
            height['missing'].append('Resolve conflicting holder axis offsets')
        # The face dimension is along the optical axis, NOT a vertical offset.
        face = compatibility._mm(mounting._attrs(holder).get('post_axis_from_face_mm'))
        evidence = height['evidence'].get(holder['id'], {})
        # Single-thread lens mounts on the shared p.260 section drawing (exclude tube mounts).
        flat = (holder['id'] in {'edmund:13-787', 'edmund:13-788', 'edmund:13-789', 'edmund:13-790'}
                and face is not None
                and 'centerline_height_mm' in evidence and required is not None
                and mounting._attrs(holder).get('optical_axis_height_mm') in (None, evidence['centerline_height_mm']))
        if flat:
            evidence['post_axis_from_face_mm'] = face
        elif (mounting._attrs(holder).get('optical_axis_height_datum') == 'D from M6 mounting face only'
              and offset is not None):
            flat = True
            height['reasons'].append(f"Using {offset} mm from the {mounting._attrs(post)['stud']} face.")
        else:
            height['missing'].append('Documented mounting flat and unambiguous vertical centerline offset')
        if include_base:
            height['missing'].append('Board-to-post-holder bottom offset; base thickness is not installed lift')
        height.update(axis_offset_mm=offset, required_post_top_height_mm=required, required_insertion_mm=None,
                      insertion_status='unknown', documented_mounting_flat=flat,
                      assumption='Target above board minus holder axis offset, only if measured from the '
                                 'mount seating flat resting directly on the post top. ' +
                                 ('Post-holder bottom offset above board unknown with base.' if include_base else
                                  'Assume post-holder bottom directly at board datum (0 mm lift).'),
                      limits='Geometry only; no verified insertion range, clamping, safety, travel or fit.')
    return height


def _insertion(height, post, sleeve):
    """Screen a required position, not a manufacturer-specified adjustment range."""
    if not (post['id'].startswith('edmund:') and post['component']['subtype'] == 'post'
            and sleeve['id'].startswith('edmund:') and sleeve['component']['subtype'] == 'post-holder'):
        height['missing'].append('Reviewed Edmund post and post-holder geometry')
        return

    def dimension(part, key):
        source = part['component'] if key == 'length_mm' else mounting._attrs(part)
        value = compatibility._mm(source.get(key))
        if value is None:
            height['missing'].append(f"{part['id']} {key}")
            return None
        height['evidence'].setdefault(part['id'], {})[key] = value
        return Decimal(str(value))

    length = dimension(post, 'length_mm')
    body = dimension(sleeve, 'length_mm')
    depth = dimension(sleeve, 'post_hole_depth_mm')
    axis = dimension(sleeve, 'locking_screw_axis_from_top_mm')
    floor = dimension(sleeve, 'bore_floor_thickness_mm')
    if None in (length, body, depth, axis, floor):
        return
    if depth + floor != body or axis >= depth:
        height['missing'].append('Resolve inconsistent bore depth, floor, locking axis or holder length')
        return
    # Keep the comparison decimal; the public post-top value is a JSON float.
    offset = height['axis_offset_mm']
    top = Decimal(str(height['target_mm'])) - Decimal(str(offset))
    insertion = body + length - top
    height['required_insertion_mm'] = float(insertion)
    height['reasons'].append(
        f'Required insertion down from rim = holder length {body} + post length {length} − required '
        f'post top {top} = {insertion} mm. Must pass locking screw axis ({axis} mm) but remain '
        f'short of bore depth ({depth} mm) and post length ({length} mm).')
    if axis < insertion < min(depth, length):
        height['insertion_status'] = 'conditional'
        height['reasons'].append('Strictly inside geometric bounds under the stated assumptions only.')
    else:
        height['insertion_status'] = 'conflict'
        height['reasons'].append('Too shallow: at or above locking screw axis.' if insertion <= axis else
                                 'Too deep: reaches or exceeds bore depth or post length.')


def _station(path, parts, target, blocked):
    if len(path) == 1:
        return {'optic_id': path[0], 'part_ids': list(path), 'status': 'unresolved', 'reason': blocked[path[0]]}
    rows = [parts[pid] for pid in path]
    roles = mounting._ROLES[:len(path)]
    checks = []
    for a, b, left, right in zip(roles, roles[1:], rows, rows[1:]):
        interface = f'{a}_to_{b}'
        checks.append({'interface': interface, 'from_id': left['id'], 'to_id': right['id'],
                       **mounting._check(left, right, interface)})
    height = _height(rows[1], target, len(path) > 4, rows[2])
    if height.get('documented_mounting_flat') and len(path) == 4:
        _insertion(height, rows[2], rows[3])
    return {'optic_id': path[0], 'part_ids': list(path), 'roles': list(roles), 'status': 'draft',
            'checks': checks, 'beam_height': height, 'aperture': _aperture(*rows[:2])}


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def plan_assembly(optic_ids: list[str], beam_height_mm: float | None = None, include_base: bool = False,
                  inventory: dict[str, int] | None = None, budget: float | None = None,
                  currency: str = 'USD', limit: int = 3) -> dict:
    """Rank up to limit draft systems, one station per occurrence, in request order.

    Example: plan_assembly(['optosigma:SLB-25-100P', 'thorlabs:AC254-050-A'], beam_height_mm=75).
    include_base requires a direct base candidate at every station. Unresolved stations
    retain their input ID in the partial BOM. The budget annotates, not filters, drafts.
    """
    if (not isinstance(optic_ids, list) or not 1 <= len(optic_ids) <= 16
            or any(not isinstance(pid, str) or not pid.strip() for pid in optic_ids)):
        raise ValueError('optic_ids must be a list of 1 to 16 non-empty part IDs')
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError('limit must be an integer from 1 to 8')
    if type(include_base) is not bool:
        raise ValueError('include_base must be a boolean')
    if beam_height_mm is not None and compatibility._mm(beam_height_mm) is None:
        raise ValueError('beam_height_mm must be a positive finite number')
    currency = bom.build_bom([], inventory, budget, currency)['currency']
    stock = Counter()
    for pid, count in (inventory or {}).items():
        stock[bom._key(pid)] += count

    requested = {bom._key(pid) for pid in optic_ids}
    index = relationships.RelationshipIndex()
    parts, canonical = {}, {}
    for part in store.load_all():
        pid = part['id']
        key = pid.casefold()
        if (key in requested or part['category'] == 'optomechanics') and key not in canonical:
            canonical[key] = pid
            parts[pid] = part
            index.add(part)
    ids = [canonical.get(bom._key(pid), pid.strip()) for pid in optic_ids]
    graph = index.build()
    roles = mounting._ROLES[:5 if include_base else 4]
    edges = defaultdict(list)
    for left, right, status, _ in graph['links']:
        if graph['roles'][right] in roles:
            edges[left].append((right, int(status == 'partial')))

    # Count all direct paths without expanding them. Explain the furthest reachable
    # interface even if no complete path exists, never substitute a shorter chain.
    blocked, counts = {}, {}
    for optic in dict.fromkeys(ids):
        frontier = Counter({optic: 1})
        if optic not in parts:
            blocked[optic] = 'Unknown part ID.'
        elif parts[optic]['category'] not in compatibility._LENSES:
            blocked[optic] = 'Expected a round lens, not ' + parts[optic]['category'] + '.'
        else:
            for role in roles[1:]:
                following = Counter()
                for pid, count in frontier.items():
                    for child, _ in edges[pid]:
                        following[child] += count
                if not following:
                    blocked[optic] = 'No supported direct link to ' + role + ': ' + {
                        'holder': 'check conventional round rim, listed diameter and edge thickness limits.',
                        'post': 'check holder thread and post stud or top thread, including genders.',
                        'post_holder': 'check explicit accepted post diameter.',
                        'base': 'check post holder base thread and explicit mating stud.',
                    }[role]
                    break
                frontier = following
        counts[optic] = 0 if optic in blocked else sum(frontier.values())

    @cache
    def price(pid, quantity):
        buy = max(0, quantity - stock[pid.casefold()])
        if not buy:
            return 0, Decimal(0)
        row = bom._pricing(parts[pid], buy, currency)
        if row['price_status'] != 'priced':
            return buy, Decimal(0)
        return 0, Decimal(str(row['unit_price'])) * buy

    zero = (0, 0, 0, 0, 0, Decimal(0))

    @cache
    def insertion_rank(mount, post, sleeve):
        height = _height(parts[mount], beam_height_mm, include_base, parts[post])
        if not height['documented_mounting_flat']:
            return 0, int(include_base)
        if include_base:
            return 0, 0
        _insertion(height, parts[post], parts[sleeve])
        status = height['insertion_status']
        return -int(status == 'conditional'), int(status == 'conflict')

    def options(optic, used):
        if optic in blocked:
            return [(zero, (optic,))]

        # For each prefix, only its best k continuations can make the next beam.
        # Cache shared tails per inventory state. Roles are disjoint, so adding a
        # part never changes the marginal cost of another part in this station.
        @cache
        def tails(pid, mount=None):
            if graph['roles'][pid] == roles[-1]:
                return [(zero, (pid,))]
            candidates = []
            for child, partial in edges[pid]:
                before, cost = price(child, used[child])
                after, new_cost = price(child, used[child] + 1)
                aperture = conditional = penalty = 0
                # Carry only the supported mount context through to the post edge.
                # Score insertion BEFORE pruning the post-holder alternatives.
                context = None
                if pid == optic:
                    holder = parts[child]
                    aperture = {'no_nominal_reduction': 0, 'clipping_risk': 1, 'unknown': 2}[
                        _aperture(parts[optic], holder)['status']]
                    if beam_height_mm is not None:
                        context = child
                elif mount is not None:
                    if graph['roles'][pid] == 'post':
                        conditional, penalty = insertion_rank(mount, pid, child)
                    else:
                        context = mount
                step = (conditional, partial, penalty, aperture, after - before, new_cost - cost)
                for score, path in tails(child, context):
                    candidates.append((_add(step, score), (pid, *path)))
            return nsmallest(limit, candidates)

        return tails(optic)

    # All systems contain identical optics, so only hardware affects relative cost.
    beam = [(zero, ())]
    for optic in ids:
        expanded = []
        for score, paths in beam:
            used = Counter(pid for path in paths for pid in path[1:])
            for delta, path in options(optic, used):
                expanded.append((_add(score, delta), (*paths, path)))
        beam = nsmallest(limit, expanded)

    results = []
    for rank, (score, paths) in enumerate(beam, 1):
        bill = bom.build_bom([pid for path in paths for pid in path], inventory, budget, currency)
        if blocked:
            bill['warnings'].append('Partial list: missing station hardware is not costed.')
            bill['total'] = None
            if bill['budget_status'] == 'within_budget':
                bill['budget_status'] = 'unknown'
        results.append({'rank': rank, 'partial_interfaces': score[1],
                        'stations': [_station(path, parts, beam_height_mm, blocked) for path in paths],
                        'bom': bill})
    return {'status': 'incomplete' if blocked else 'draft', 'optic_ids': ids,
            'requested_roles': list(roles), 'path_counts': counts, 'unresolved': blocked,
            'ranking': 'Bounded beam search, not a global optimum. Prefer more conditional insertion screens '
                       'inside geometric bounds, fewer partial links, fewer geometric conflicts (with base: '
                       'documented mounting flats), nominal aperture coverage, fewer unpriced hardware '
                       'units, then lower known hardware subtotal and IDs. Unknown costs are not quotes.',
            'limits': 'Unverified direct paths only. Check retention, aperture, thread engagement, hardware, '
                      'insertion, installed height and inter-station clearance. Board attachment not selected.',
            'results': results}
