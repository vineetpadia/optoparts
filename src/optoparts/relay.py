"""Screen finite-conjugate, inverted 4f relays using catalog prescriptions in air."""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from decimal import Decimal
from heapq import nsmallest

from . import bom, equivalents, optics, prototype, store


_MAX_TRACES = 100


@dataclass
class _Arm:
    part: dict
    f: float
    thickness: float
    outer: float  # outer vertex to object or image
    inner: float  # inner vertex to shared Fourier plane
    pupil_radius: float  # maximum paraxial radius in the collimated space
    price: Decimal
    price_for_two: Decimal


def _arm(part, wavelength, currency):
    check = (part.get('checks') or {}).get('prescription') or {}
    if not part.get('lens') or check.get('passed') is not True:
        return None
    spec = equivalents._lens(part)
    if not spec or spec['efl_mm'] <= 0:
        return None
    aperture = spec.get('clear_aperture_mm')
    if not equivalents._finite(aperture) or not 0 < aperture <= spec['diameter_mm']:
        return None
    coating = part.get('coating') or {}
    if not coating.get('bands') and coating.get('kind') != 'uncoated':
        return None
    if equivalents._spectral_status(part, spec, wavelength) == 'outside_listed_range':
        return None  # In particular, do not broaden single-line coatings.
    surfaces = spec.get('surfaces') or []
    if len(surfaces) < 2 or surfaces[-1]['material'] != 'AIR' or surfaces[-1]['thickness_mm'] != 0:
        return None
    for s in surfaces:
        radius = s['radius_mm']
        if radius is not None and (not equivalents._finite(radius) or radius == 0):
            return None
        if not s['material'] or s['material'].upper() == 'MIRROR':
            return None
    if any(not equivalents._finite(s['thickness_mm']) or s['thickness_mm'] <= 0 for s in surfaces[:-1]):
        return None

    # prototype models positive lenses flipped, i.e. object -> collimated space.
    # For M = [A B; C D], FFD = -D/C and BFD = -A/C. By reversibility the
    # same distances apply from the image towards the unflipped second lens.
    lens = prototype._prescription(part, wavelength, False, currency)
    if not lens:
        return None
    f = lens.f
    outer, inner = lens.d * f, lens.heights[-1][0] * f
    _, _, peak = lens.transmit(outer, 1.)
    if not all(math.isfinite(x) and x > 0 for x in (f, outer, inner, peak, lens.length)):
        return None
    # Unit slope at the outer focus gives height f in the collimated space.
    # Check every surface, not just the ray height at the first vertex.
    pupil_radius = (aperture / 2) * f / peak
    price = Decimal(str(lens.cost)) if lens.cost is not None else Decimal('Infinity')
    quote = bom._pricing(part, 2, currency)
    two = 2 * Decimal(str(quote['unit_price'])) if quote['price_status'] == 'priced' else Decimal('Infinity')
    return _Arm(part, f, lens.length, outer, inner, pupil_radius, price, two)


def _pairs(arms, target, na, tolerance, max_length, budget):
    arms.sort(key=lambda arm: arm.f)
    focals = [arm.f for arm in arms]
    for first in arms:
        radius = first.f * na
        if radius > first.pupil_radius:
            continue
        ideal = target * first.f
        lo = bisect_left(focals, ideal * (1 - tolerance))
        hi = bisect_right(focals, ideal * (1 + tolerance))
        for i in range(lo, hi):
            second = arms[i]
            if radius > second.pupil_radius:
                continue
            gap = first.inner + second.inner
            length = first.outer + first.thickness + gap + second.thickness + second.outer
            if length > max_length:
                continue
            mag = -second.f / first.f
            error = abs(1 + mag / target)
            if error > tolerance:
                continue
            cost = first.price_for_two if first is second else first.price + second.price
            if budget is not None and cost > budget:
                continue
            key = (error, cost, length, first.part['id'], second.part['id'])
            yield key, first, second, mag, gap


def _check(first, second, gap, mag, wavelength, na):
    elements = [{'part': first.part, 'gap_before_mm': 0., 'flipped': True},
                {'part': second.part, 'gap_before_mm': gap, 'flipped': False}]
    source = {'type': 'point', 'distance_mm': first.outer, 'na': na}
    trace = optics.simulate(elements, wavelength, source, image_distance_mm=second.outer)
    if trace.get('error') or trace['rays_vignetted'] or trace['afocal'] or trace['output_direction'] != '+z':
        return None
    if not all(equivalents._finite(trace.get(k)) for k in (
            'paraxial_image_distance_mm', 'spot_rms_radius_um', 'spot_max_radius_um',
            'image_space_na', 'airy_radius_um')):
        return None
    if not math.isclose(trace['paraxial_image_distance_mm'], second.outer, rel_tol=1e-5):
        return None

    # An axial point alone cannot check inversion. Trace a near-axis parallel
    # ray from a displaced object point to the very same fixed image plane.
    surfaces = optics.build_system(elements)
    height = 1e-3
    ray = optics.trace(surfaces, [[0., height, -first.outer]], [[0., 0., 1.]], wavelength)
    if not ray.alive[0] or ray.D[0, 2] <= 0:
        return None
    image_z = surfaces[-1].z + second.outer
    y = ray.P[0, 1] + (image_z - ray.P[0, 2]) * ray.D[0, 1] / ray.D[0, 2]
    measured = float(y / height)
    if not math.isclose(measured, mag, rel_tol=1e-5):
        return None

    fourier_z = first.thickness + first.inner
    return {
        'elements': [dict(part_id=e['part']['id'], gap_before_mm=e['gap_before_mm'], flipped=e['flipped'])
                     for e in elements],
        'source': source, 'wavelength_nm': wavelength,
        'magnification': mag, 'ray_magnification': measured, 'efl_mm': [first.f, second.f],
        'object_distance_mm': first.outer, 'image_distance_mm': second.outer,
        'air_gap_mm': gap, 'vertex_length_mm': surfaces[-1].z,
        'object_z_mm': -first.outer, 'fourier_z_mm': fourier_z, 'image_z_mm': image_z,
        'principal_planes_mm': [
            {'front_z_mm': first.f - first.outer, 'back_z_mm': fourier_z - first.f},
            {'front_z_mm': fourier_z + second.f, 'back_z_mm': image_z - second.f},
        ],
        'spot_rms_radius_um': trace['spot_rms_radius_um'], 'ray_trace': trace,
    }


def design_relay(wavelength_nm: float, magnification: float, input_na: float,
                 tolerance_pct: float = 2.0, max_length_mm: float = 500.0,
                 budget: float | None = None, currency: str = 'USD', limit: int = 3) -> dict:
    """Design a 4f relay for a positive magnification magnitude and object-side NA.

    Returned lateral magnifications are negative. Length includes both conjugates.
    Pass elements, wavelength_nm, source AND image_distance_mm to simulation/export
    to keep the paraxial image plane rather than refocusing for aberrations.
    """
    for name, value in [('wavelength_nm', wavelength_nm), ('magnification', magnification),
                        ('input_na', input_na), ('tolerance_pct', tolerance_pct),
                        ('max_length_mm', max_length_mm)]:
        if not equivalents._finite(value) or value <= 0:
            raise ValueError(f'{name} must be finite and positive')
    if input_na >= 1:
        raise ValueError('input_na must be less than 1 in air')
    if tolerance_pct >= 100:
        raise ValueError('tolerance_pct must be less than 100')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('limit must be between 1 and 20')
    currency = bom.build_bom([], budget=budget, currency=currency)['currency']
    arms = []
    for part in store.load_all():
        if part['category'] != 'lens':
            continue
        try:
            arm = _arm(part, wavelength_nm, currency)
        except (KeyError, ValueError, ArithmeticError):
            continue  # Incomplete prescription or dispersion unavailable at this wavelength.
        if arm:
            arms.append(arm)

    pairs = _pairs(arms, magnification, input_na, tolerance_pct / 100, max_length_mm,
                   Decimal(str(budget)) if budget is not None else None)
    shortlist = nsmallest(_MAX_TRACES, pairs, key=lambda pair: pair[0])
    matches = []
    for key, first, second, mag, gap in shortlist:
        result = _check(first, second, gap, mag, wavelength_nm, input_na)
        if result:
            error, _, length = key[:3]
            result.update(magnification_error_pct=error * 100, total_length_mm=length)
            matches.append(((result['spot_rms_radius_um'], key), result))
    results = []
    for _, result in nsmallest(limit, matches, key=lambda match: match[0]):
        ids = [e['part_id'] for e in result['elements']]
        result['lens_bom'] = bom.build_bom(ids, budget=budget, currency=currency)
        results.append(result)
    return {
        'requirements': dict(wavelength_nm=wavelength_nm, magnification=magnification, input_na=input_na,
                             tolerance_pct=tolerance_pct, max_length_mm=max_length_mm, budget=budget,
                             currency=currency),
        'eligible_lenses': len(arms), 'ray_checked': len(shortlist), 'results': results,
        'limits': [
            f'At most {_MAX_TRACES} pairs traced, shortlisted by magnification error, lens cost and length; '
            'ranked by on-axis RMS radius at the fixed paraxial image. Not exhaustive.',
            'Input magnification is a magnitude; signed output is inverted. z=0 at first vertex, +z along light. '
            'Length is object to image. Use image_distance_mm for simulation and export.',
            'Monochromatic point source in air. Recorded clear apertures only; clipped samples rejected. '
            'Near-axis inversion check does not verify field of view or off-axis image quality.',
            'Budget covers lenses only. Verify transmission, alignment, mechanical clearance and availability.',
        ],
    }
