"""Optional hardware for one named interface, not a BOM or an assembly check.

Retaining-ring OD and pitch alone do not identify a holder's mating thread.
Likewise, unordered post ends with a preinstalled stud do not identify a free
mounting end. Neither supplies an association here.
"""
from __future__ import annotations

import re

from . import compatibility, mounting


_HOLES = ('post_thread', 'top_thread', 'bottom_thread', 'base_thread', 'hole_thread')
_SCREW_CALLS = {
    'table_slot_screw_options': 'table slot screw option',
    'post_holder_clearance_screw_options': 'post holder clearance screw option',
    'post_attachment_screw_thread': 'post attachment screw',
    'clamp_fixing_screw_thread': 'clamp fixing screw',
}
# M3 and M8 also occur on the reviewed Standa hardware. No default pitch.
_NOMINAL = {'M3', 'M4', 'M6', 'M8'}
_THREADS = mounting._THREADS | _NOMINAL


def _interfaces(attrs):
    for key in _HOLES:
        if attrs.get(key + '_gender') != 'female':
            continue
        if key == 'top_thread' and ('stud' in attrs or attrs.get('stud_preinstalled')):
            continue
        labels = mounting._thread_labels(attrs.get(key))
        if labels <= _THREADS:
            for label in sorted(labels):
                yield 'female ' + key.replace('_', ' '), label, False
    # A specified screw through a slot is not evidence of a tapped hole.
    for key, name in _SCREW_CALLS.items():
        raw = attrs.get(key)
        if not isinstance(raw, str):
            continue
        labels = {s.strip() for s in raw.split(' or ')}
        if labels <= _THREADS:
            for label in sorted(labels):
                yield name, label, True


def _male(attrs, key):
    label = attrs.get(key)
    if attrs.get(key + '_gender') == 'male' and isinstance(label, str) and label in _THREADS:
        return label
    return None


def _candidate(interfaces, thickness, pid, kind, ends, length):
    reasons = []
    partial = False
    for name, label, screw_only in interfaces:
        if screw_only:
            # Conservatively omit screws that cannot span the full plate.
            # This does not establish grip, seating depth or required length.
            if kind != 'screw' or (thickness and length and length <= thickness):
                continue
        for male, description in ends:
            nominal = label in _NOMINAL or male in _NOMINAL
            if label != male and not (nominal and label.split()[0] == male.split()[0]):
                continue
            partial |= nominal or screw_only
            reasons.append(f'{name} {label} vs {description}')
    if not reasons:
        return None
    check = 'other end, ' if kind == 'stud' else 'head seating, '
    if partial:
        check += 'pitch, '
    evidence = ' or '.join(reasons) + f'. One end only; check {check}length, engagement, clearance and supply.'
    return dict(id=pid, kind=kind, evidence=evidence, status='partial' if partial else 'designation_match')


class HardwareIndex:
    """Index only public records passed to add(), in any order. One row per candidate SKU."""

    def __init__(self):
        self._parts = {}
        self._hardware = {}
        self._ring_threads = {}
        self._rings = {}

    def add(self, raw: dict) -> None:
        if raw.get('category') != 'optomechanics' or not raw.get('component'):
            return
        component = raw['component']
        attrs = mounting._attrs(raw)
        subtype = component['subtype']
        pid = raw['id']
        # Compare a documented retaining thread against the RR table, never
        # against the optic diameter. Not a manufacturer pairing or inclusion claim.
        if pid.startswith('optosigma:'):
            thread = attrs.get('retaining_ring_thread')
            if isinstance(thread, str) and (m := re.fullmatch(r'M([0-9]+(?:\.[0-9]+)?) x (0.75|1)', thread)):
                self._ring_threads[pid] = tuple(map(float, m.groups()))
            if subtype == 'retaining-ring' and pid.startswith('optosigma:RR-'):
                outer = compatibility._mm(component.get('diameter_mm'))
                pitch = compatibility._mm(attrs.get('screw_pitch_mm'))
                if outer and pitch:
                    self._rings[pid] = (outer, pitch, attrs.get('quantity'))
        if subtype == 'thread-adapter':
            a, b = _male(attrs, 'thread_a'), _male(attrs, 'thread_b')
            if a and b:
                ends = [(a, f'male stud A/B {a}')] if a == b else [
                    (a, f'male stud A {a} (B {b})'), (b, f'male stud B {b} (A {a})')]
                self._hardware[pid] = 'stud', ends, None
        elif subtype == 'mounting-screw':
            if screw := _male(attrs, 'screw_thread'):
                length = compatibility._mm(attrs.get('under_head_length_mm'))
                self._hardware[pid] = 'screw', [(screw, f'male screw {screw}')], length
        elif interfaces := list(_interfaces(attrs)):
            self._parts[pid] = interfaces, compatibility._mm(component.get('thickness_mm'))

    def build(self) -> dict:
        result = {}
        hardware = sorted(self._hardware.items())
        for pid, (interfaces, thickness) in sorted(self._parts.items()):
            for hid, spec in hardware:
                if row := _candidate(interfaces, thickness, hid, *spec):
                    result.setdefault(pid, []).append(row)
        for pid, thread in sorted(self._ring_threads.items()):
            for hid, (od, pitch, pack) in sorted(self._rings.items()):
                if (od, pitch) == thread:
                    note = f' Pack of {pack}.' if pack else ''
                    reason = (f'Holder thread M{od:g} x {pitch:g}; ring OD {od:g} mm and pitch {pitch:g} mm.'
                              f'{note} Dimensions only. Confirm SKU, engagement, aperture, washer and inclusion.')
                    result.setdefault(pid, []).append(dict(id=hid, kind='retaining ring', evidence=reason,
                                                           status='partial'))
        return result
