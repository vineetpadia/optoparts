"""Evidence-only screening of an ordered optic-to-breadboard chain."""
from __future__ import annotations

from . import compatibility, store

# Only interpret designations used in the reviewed post/mount records.
_THREADS = {"M4", "M6", "M4 x 0.7", "M6 x 1", "8-32", "1/4-20"}
_OPTICS = compatibility._LENSES | {"mirror", "catalog-mirror"}
_ROLES = ("optic", "holder", "post", "post_holder", "base", "breadboard")
_MECHANICS = {
    "holder": {"mirror-mount", "kinematic-mirror-mount"},
    "post": {"post", "mounting-post", "pillar-post", "pedestal-post"},
    "post_holder": {"post-holder"},
    "base": {"base", "base-plate", "mount-base", "base-mount", "magnetic-base", "kinematic-base", "table-clamp"},
    "breadboard": {"optical-breadboard"},
}


def _role(part: dict) -> str:
    if part["category"] != "optomechanics":
        return "optic" if part["category"] in _OPTICS else "unsupported"
    if compatibility._holder(part) or 'post_thread' in _attrs(part):
        return "holder"
    subtype = part["component"]["subtype"]
    return next((role for role, types in _MECHANICS.items() if subtype in types), "unsupported")


def _attrs(part: dict) -> dict:
    return part["component"].get("attributes") or {}


def _stud_candidates(left: set[str], right: set[str]) -> list[dict]:
    """Screen separate double-ended studs for two tapped holes. Never infer metric pitch."""
    def accepts(end, options):
        return end in options or (end in ('M4', 'M6') and any(s.split()[0] == end for s in options))

    candidates = []
    for part in store.load_all():
        if part['category'] != 'optomechanics' or part['component']['subtype'] != 'thread-adapter':
            continue
        attrs = _attrs(part)
        if not (attrs.get('thread_a_gender') == attrs.get('thread_b_gender') == 'male'):
            continue
        for a, b in (('thread_a', 'thread_b'), ('thread_b', 'thread_a')):
            if not (accepts(attrs.get(a), left) and accepts(attrs.get(b), right)):
                continue
            missing = ['Thread engagement depth at both ends', 'Shoulder and seating clearance']
            if any(attrs[k] in ('M4', 'M6') for k in (a, b)):
                missing.append('Confirm metric pitch on both mating parts and stud')
            candidates.append({'part_id': part['id'], 'from_thread': attrs[a], 'to_thread': attrs[b],
                               'overall_length_mm': attrs.get('overall_length_mm'), 'missing': missing,
                               'sources': part.get('sources', []), 'status': 'unverified'})
            break
    return candidates


def _thread_labels(raw) -> set[str]:
    return {s.strip() for s in raw.split("&")} if isinstance(raw, str) else set()


def _threads(left: dict, right: dict, left_key: str, right_key: str, *, include_studs: bool = True) -> dict:
    """Compare only the named interfaces. '&' separates listed alternatives, not '/'."""
    evidence = {left_key: _attrs(left).get(left_key), right_key: _attrs(right).get(right_key)}
    missing = []
    options = []
    for key, raw in evidence.items():
        labels = _thread_labels(raw)
        if not labels or not labels <= _THREADS:
            missing.append(f"Unambiguous {key.replace('_', ' ')} designation (component.attributes.{key})")
        options.append(labels)
    a, b = options
    shared = sorted(a & b)
    status = 'unknown'
    reasons = []
    if not missing:
        if shared:
            reasons.append(f"Shared designation: {', '.join(shared)}.")
            if all(label in ('M4', 'M6') for label in shared):
                missing.append('Explicit metric pitch on both sides')
            else:
                status = 'thread_designation_match'
        elif {s.split()[0] for s in a} & {s.split()[0] for s in b}:
            missing.append('Explicit pitch on both metric threads')
        else:
            status = 'incompatible'
            reasons.append(f"No shared thread: {left_key} = {evidence[left_key]}, {right_key} = {evidence[right_key]}.")

    genders = {}
    for part, key in ((left, left_key), (right, right_key)):
        gender = _attrs(part).get(key + '_gender')
        genders[key] = gender
        if gender not in ('male', 'female'):
            missing.append(f'Mating gender of {key}')
    first, second = genders.values()
    if first == second and first in ('male', 'female'):
        status = 'incompatible'
        hardware = 'a separate stud' if first == 'female' else 'a coupler'
        reasons.append(f'Both ends are {first}; no direct engagement. Check whether {hardware} is available.')
    elif missing and status != 'incompatible':
        status = 'unknown'
    studs = []
    if include_studs and first == second == 'female' and a and b and (a | b) <= _THREADS:
        studs = _stud_candidates(a, b)
    if (left_key, right_key) == ('post_thread', 'stud'):
        depth = compatibility._mm(_attrs(left).get('post_thread_depth_mm'))
        projection = compatibility._mm(_attrs(right).get('stud_projection_mm'))
        if depth and projection and projection > depth:
            status = 'incompatible'
            reasons.append(f'Stud projects {projection} mm into a {depth} mm tap; no direct flush seating.')
    return {'status': status, 'evidence': evidence, 'genders': genders, 'shared_designations': shared,
            'stud_candidates': studs,
            'missing': missing, 'reasons': reasons,
            'limits': 'Direct thread only; check engagement depth, shoulder clearance and included hardware.'}


def _post_diameter(post: dict, holder: dict) -> dict:
    # A holder's component.diameter_mm is not the diameter it accepts.
    diameter = compatibility._mm(post["component"].get("diameter_mm"))
    accepted = compatibility._mm(_attrs(holder).get("post_diameter_mm"))
    status = "unknown"
    missing, reasons = [], []
    if diameter is None:
        missing.append("post component.diameter_mm")
    if accepted is None:
        missing.append("post holder component.attributes.post_diameter_mm (accepted post diameter)")
    if not missing:
        status = "diameter_match" if diameter == accepted else "incompatible"
        reasons.append(f"Post diameter {diameter} mm; holder accepts {accepted} mm.")
    return {"status": status, "evidence": {"diameter_mm": diameter, "post_diameter_mm": accepted},
            "missing": missing, "reasons": reasons, "limits": "Diameter only; verify clamping and insertion depth."}


def _thread_keys(interface: str, right: dict) -> tuple[str, str] | None:
    if interface == "holder_to_post":
        # Prefer a projecting stud over the tapped end into which it is installed.
        key = "top_thread" if "top_thread" in _attrs(right) and "stud" not in _attrs(right) else "stud"
        return "post_thread", key
    # Require an explicit mating fastener, not just another threaded hole or a generic thread.
    if interface == "post_holder_to_base":
        return "base_thread", "post_holder_stud"
    if interface == "base_to_breadboard":
        return "breadboard_stud", "hole_thread"
    return None


def _check(left: dict, right: dict, interface: str) -> dict:
    if interface == "optic_to_holder":
        return compatibility.check(left, right)
    if interface == "post_to_post_holder":
        return _post_diameter(left, right)
    if keys := _thread_keys(interface, right):
        return _threads(left, right, *keys)
    return {"status": "unknown", "missing": [],
            "reasons": ["Unsupported adjacency; supply parts in optic, holder, post, post holder, base, breadboard order."]}


def _height(parts: list[dict], roles: list[str], target: float | None) -> dict:
    if target is None:
        return {"status": "not_requested", "target_mm": None}
    evidence = {}
    for i, (part, role) in enumerate(zip(parts, roles)):
        if role == "holder":
            keys = ('optical_axis_height_mm', 'centerline_height_mm')
            if _attrs(part).get('optical_axis_height_datum') == 'D from M6 mounting face only':
                stud = _attrs(parts[i + 1]).get('stud') if roles[i:i+2] == ['holder', 'post'] else None
                keys = {'M6 x 1': ('optical_axis_height_mm',), '1/4-20': ('inch_face_axis_height_mm',)}.get(stud, ())
            for key in keys:
                if (value := compatibility._mm(_attrs(part).get(key))) is not None:
                    evidence.setdefault(part["id"], {})[key] = value
    missing = ["Installed post height range above the breadboard, including insertion depth and base offset",
               "Common mounting datum for the holder and post"]
    if not evidence:
        missing.append("Holder optical axis height")
    return {"status": "unknown", "target_mm": target, "evidence": evidence, "missing": missing,
            "reasons": ["Nominal part lengths do not establish installed beam height."]}


def check_mounting_chain(part_ids: list[str], beam_height_mm: float | None = None) -> dict:
    """Screen 2–6 adjacent parts in optic → holder → post → post holder → base → breadboard order.

    Subchains are allowed. Unknown IDs or invalid inputs raise ValueError. Each check
    describes only the stated dimensions or thread designations. A known conflict
    overrides missing data; even all nominal matches cannot certify the assembly.
    """
    if (not isinstance(part_ids, list) or not 2 <= len(part_ids) <= len(_ROLES)
            or any(not isinstance(pid, str) or not pid.strip() for pid in part_ids)):
        raise ValueError("part_ids must be a list of 2 to 6 non-empty part IDs")
    if beam_height_mm is not None and compatibility._mm(beam_height_mm) is None:
        raise ValueError("beam_height_mm must be a positive finite number")
    parts = []
    for pid in part_ids:
        part = store.get(pid)
        if part is None:
            raise ValueError(f"unknown part {pid!r}")
        parts.append(part)
    roles = [_role(part) for part in parts]
    checks = []
    for i, (left, right) in enumerate(zip(parts, parts[1:])):
        interface = f"{roles[i]}_to_{roles[i + 1]}"
        checks.append({"interface": interface, "from_id": left["id"], "to_id": right["id"],
                       **_check(left, right, interface)})
    conflict = any(row["status"] == "incompatible" for row in checks)
    return {"status": "incompatible" if conflict else "unknown", "part_ids": [p["id"] for p in parts],
            "roles": roles, "missing_roles": [role for role in _ROLES if role not in roles],
            "checks": checks, "beam_height": _height(parts, roles, beam_height_mm),
            "sources": {p['id']: p.get('sources', []) for p in parts},
            "limits": "Direct interfaces only. Nominal matches do not establish retention, clearance or assembly fit."}
