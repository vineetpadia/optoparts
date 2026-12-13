"""First-order Galilean and Keplerian design with prescription-based ray checks and purchasing estimates."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from heapq import nsmallest

from . import bom, compatibility, materials, optics, store


@dataclass
class _Lens:
    part: dict
    # Height rows at each surface, then the final reduced-angle row (n * theta).
    heights: list[tuple[float, float]]
    c: float
    d: float
    length: float
    aperture: float
    cost: float | None
    on_hand: bool

    @property
    def f(self):
        return -1 / self.c

    def transmit(self, height, slope):
        radii = [a * height + b * slope for a, b in self.heights]
        return radii[-1], self.c * height + self.d * slope, max(map(abs, radii))


def _prescription(part, wavelength, on_hand, currency, *, flip=None):
    lens = part['lens']
    aperture = lens.get('clear_aperture_mm')
    if not aperture or aperture <= 0 or not store.covers_wavelength(part, wavelength):
        return None
    # Both lenses present their catalog collimated side to the outside of the telescope.
    if flip is None:
        flip = lens['efl_mm'] > 0
    surfaces, length = optics.element_surfaces(part, flipped=flip)
    a, b, c, d, n = 1., 0., 0., 1., 1.
    heights = []
    for radius, thickness, medium, _, _ in surfaces:
        heights.append((a, b))
        out = materials.n(medium, wavelength)
        power = (out - n) / radius if radius is not None else 0.
        c, d = c - power * a, d - power * b
        a, b = a + thickness * c / out, b + thickness * d / out
        n = out
    if (not heights or n != 1 or thickness != 0 or not all(map(math.isfinite, (a,b,c,d)))
            or c * lens['efl_mm'] >= 0):
        return None
    quote = bom._pricing(part, 0 if on_hand else 1, currency)
    cost = 0. if on_hand else quote['unit_price'] if quote['price_status'] == 'priced' else None
    return _Lens(part, heights, c, d, length, aperture, cost, on_hand)


def _pairs(inputs, positive, target, radius, slope, tolerance, max_length, budget):
    positive.sort(key=lambda lens: lens.f)
    focals = [lens.f for lens in positive]
    for first in inputs:
        y, u, peak = first.transmit(radius, slope)
        if 2 * peak > first.aperture:
            continue
        ideal = abs(first.f) * target
        lo = bisect_left(focals, ideal * (1 - tolerance))
        hi = bisect_right(focals, ideal * (1 + tolerance))
        for second in positive[lo:hi]:
            # Set C of M2 * translation(gap) * M1 to zero, not gap = nominal f1+f2.
            focus = -first.heights[-1][0] / first.c
            gap = focus - second.d / second.c
            if first.f > 0 and (second.f <= first.f or not 0 < focus < gap):
                continue  # An expanding Keplerian must have a real intermediate focus in air.
            length = gap + first.length + second.length
            if gap <= 0 or length > max_length:
                continue
            output, angle, peak2 = second.transmit(y + gap * u, u)
            mag = abs(output) / radius
            error = abs(mag / target - 1)
            if error > tolerance or 2 * peak2 > second.aperture:
                continue
            costs = (first.cost, second.cost)
            known = sum(cost or 0 for cost in costs)
            if budget is not None and known > budget + 1e-9:
                continue
            # Separate complete estimates from unknowns. Use a finite shortlist, not an
            # exhaustive real-ray optimization. Reuse owned parts within a price class.
            # Less than 1% outside a centered circular aperture needs D/w >= sqrt(2 ln 100).
            truncation = min(first.aperture / peak, second.aperture / peak2) < math.sqrt(2 * math.log(100))
            key = (None in costs, -(first.on_hand + second.on_hand), truncation, known, error, length)
            yield key, first, second, gap, length, mag, peak, peak2, abs(angle) * 1000


def _spacing_sweep(first, second, gap, radius, slope):
    """Paraxial sensitivity at a plane 1 m beyond the moving second lens."""
    y, u, _ = first.transmit(radius, slope)
    rows = []
    for offset in (-0.5, -0.1, 0., 0.1, 0.5):
        if gap + offset <= 0:
            continue
        h, angle, peak = second.transmit(y + (gap + offset) * u, u)
        rows.append({'gap_offset_mm': offset, 'diameter_after_1m_mm': 2 * abs(h + 1000 * angle),
                     'divergence_mrad': 1000 * abs(angle), 'within_second_aperture': 2 * peak <= second.aperture})
    return rows


def design_expander(wavelength_nm: float, input_diameter_mm: float, magnification: float,
                    m2: float = 1.0, tolerance_pct: float = 2.0, max_length_mm: float = 300.0,
                    inventory: dict[str, int] | None = None, budget: float | None = None,
                    currency: str = 'USD', inventory_only: bool = False, limit: int = 3,
                    architecture: str = 'galilean') -> dict:
    """Screen afocal expanders for a circular input waist at the first vertex."""
    if architecture not in ('galilean', 'keplerian'):
        raise ValueError('architecture must be galilean or keplerian')
    keplerian = architecture == 'keplerian'
    for name, value in [('wavelength_nm', wavelength_nm), ('input_diameter_mm', input_diameter_mm),
                        ('magnification', magnification), ('m2', m2), ('max_length_mm', max_length_mm),
                        ('tolerance_pct', tolerance_pct)]:
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{name} must be finite and positive')
    if magnification <= 1 or m2 < 1 or tolerance_pct >= 100:
        raise ValueError('Expected magnification > 1, m2 >= 1, tolerance_pct < 100')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('limit must be between 1 and 20')
    currency = bom.build_bom([], inventory, budget, currency)['currency']
    owned = {k.strip().casefold() for k, v in (inventory or {}).items() if v}
    positive, inputs = [], []
    for part in store.load_all():
        if part['category'] != 'lens':
            continue
        on_hand = part['id'].casefold() in owned
        if inventory_only and not on_hand:
            continue
        try:
            if keplerian and part['lens']['efl_mm'] <= 0:
                continue
            lens = _prescription(part, wavelength_nm, on_hand, currency)
            if lens and lens.f > 0:
                positive.append(lens)
                if keplerian:
                    entrance = _prescription(part, wavelength_nm, on_hand, currency, flip=False)
                    if entrance:
                        inputs.append(entrance)
            elif lens and not keplerian:
                inputs.append(lens)
        except (KeyError, ValueError, ZeroDivisionError):
            continue  # Missing dispersion data or invalid prescription.
    radius = input_diameter_mm / 2
    slope = complex(0, -m2 * wavelength_nm * 1e-6 / (math.pi * radius))
    tol = tolerance_pct / 100
    candidates = _pairs(inputs, positive, magnification, radius, slope, tol, max_length_mm, budget)
    shortlist = nsmallest(50 * limit, candidates, key=lambda pair: pair[0])
    results = []
    examined = 0
    mounts = {}
    for _, first, second, gap, length, mag, peak, peak2, divergence in shortlist:
        examined += 1
        elements = [{'part': first.part, 'gap_before_mm': 0., 'flipped': False},
                    {'part': second.part, 'gap_before_mm': gap, 'flipped': True}]
        source = {'type': 'collimated', 'beam_diameter_mm': input_diameter_mm}
        trace = optics.simulate(elements, wavelength_nm, source)
        if not trace['afocal'] or trace.get('error') or trace['rays_vignetted']:
            continue
        actual = trace['output_beam_diameter_mm'] / input_diameter_mm
        if ((trace['beam_magnification'] < 0) != keplerian or not math.isfinite(actual)
                or actual <= 1 or abs(actual / magnification - 1) > tol):
            continue
        ids = [first.part['id'], second.part['id']]
        cost = bom.build_bom(ids, inventory, budget, currency)
        if budget is not None and cost['budget_status'] != 'within_budget':
            continue
        for pid in ids:
            if pid not in mounts:
                mounts[pid] = compatibility.find_mounts(pid, limit=2)
        design = [{'part_id': e['part']['id'], 'gap_before_mm': e['gap_before_mm'],
                   'flipped': e['flipped']} for e in elements]
        results.append({'elements': design, 'source': source, 'wavelength_nm': wavelength_nm,
                        'architecture': architecture, 'efl_mm': [first.f, second.f],
                        'intermediate_focus_after_first_mm': -first.heights[-1][0] / first.c if keplerian else None,
                        'vertex_length_mm': length, 'air_gap_mm': gap, 'ray_trace': trace,
                        'gaussian': {'magnification': mag, 'output_diameter_mm': input_diameter_mm * mag,
                                     'divergence_mrad': divergence,
                                     'peak_radius_mm': [peak, peak2],
                                     'max_clipped_fraction_per_aperture': [
                                         math.exp(-0.5 * (lens.aperture / r)**2)
                                         for lens, r in ((first, peak), (second, peak2))]},
                        'gap_sensitivity': _spacing_sweep(first, second, gap, radius, slope),
                        'mount_candidates': [mounts[pid] for pid in ids], 'lens_bom': cost})
        if len(results) == limit:
            break
    return {'results': results, 'ray_checked': examined,
            'requirements': dict(architecture=architecture, wavelength_nm=wavelength_nm, input_diameter_mm=input_diameter_mm,
                                 magnification=magnification, m2=m2, tolerance_pct=tolerance_pct,
                                 max_length_mm=max_length_mm, inventory_only=inventory_only, budget=budget, currency=currency),
            'eligible_lenses': {'negative': 0 if keplerian else len(inputs), 'positive': len(positive)},
            'limits': [
                *(['Real intermediate paraxial focus measured from first lens rear vertex. Inverted beam. No irradiance or damage assessment.'] if keplerian else []),
                'Pairs with recorded clear apertures only. Shortlist favors priced pairs, inventory, clipping below 1% per aperture, then cost; not exhaustive.',
                'Gaussian: centered 1/e² waist at first vertex, paraxial M² envelope without truncation. Divergence is a half-angle.',
                'Ray trace: collimated geometric pupil out to input radius. Check residual divergence, clipping and alignment separately.',
                'Length is vertex to vertex. Budget and inventory cover lenses only; holders are suggestions. Verify mechanical clearance and stock.',
            ]}
