"""Select one catalog lens to focus an on-axis, collimated circular pupil in air."""
from __future__ import annotations

import math
from heapq import nsmallest

from . import bom, equivalents, materials, optics, store


_MAX_TRACES = 100


def _paraxial_bfl(part: dict, wavelength_nm: float) -> float | None:
    """Propagate a unit-height parallel ray using reduced angle n*theta."""
    surfaces, length = optics.element_surfaces(part)
    if (len(surfaces) < 2 or length <= 0 or surfaces[-1][1] != 0
            or surfaces[-1][2].upper() != 'AIR'):
        return None
    height, angle, index = 1., 0., 1.
    for radius, thickness, medium, _, _ in surfaces:
        out = materials.n(medium, wavelength_nm)
        if not math.isfinite(out) or out <= 0 or thickness < 0:
            return None
        if radius is not None:
            if not math.isfinite(radius) or radius == 0:
                return None
            angle -= height * (out - index) / radius
        height += thickness * angle / out
        index = out
    if angle >= 0:
        return None
    return -height / angle


def _focus_window(bfl):
    """Half-width of optics.simulate's best-focus search around paraxial focus."""
    return max(5., 0.2 * abs(bfl))


def _candidates(wavelength, diameter, target, tolerance, budget, currency):
    for part in store.load_all():
        if part['category'] != 'lens':
            continue  # No catalog-only/aspheric/cylindrical listings.
        lens = equivalents._lens(part)  # Round forms only, with valid nominal dimensions.
        if not lens or lens['efl_mm'] <= 0:
            continue
        aperture = lens.get('clear_aperture_mm')
        if not aperture or not diameter <= aperture <= lens['diameter_mm']:
            continue
        bands = (part.get('coating') or {}).get('bands') or []
        if bands and not any(b['min_nm'] <= wavelength <= b['max_nm'] for b in bands):
            continue
        try:
            bfl = _paraxial_bfl(part, wavelength)
        except (KeyError, ValueError, ArithmeticError):
            continue  # Missing glass, outside its dispersion range, or invalid prescription.
        if bfl is None or not math.isfinite(bfl) or bfl <= 0:
            continue
        # Don't apply the final tolerance to a paraxial estimate.
        if abs(bfl - target) > tolerance + _focus_window(bfl):
            continue
        quote = bom._pricing(part, 1, currency)
        price = quote['unit_price'] if quote['price_status'] == 'priced' else math.inf
        if budget is not None and price > budget:
            continue
        yield abs(bfl - target), price, part['id'], part


def select_focusing_lens(wavelength_nm: float, input_diameter_mm: float, working_distance_mm: float,
                         tolerance_pct: float = 5.0, budget: float | None = None,
                         currency: str = 'USD', limit: int = 5) -> dict:
    """Rank single-part lenses by geometric RMS radius at best focus.

    Working distance is measured from the last surface vertex, not a principal
    plane or a mount. The pupil diameter is a hard edge, not a Gaussian width.
    """
    for name, value in [('wavelength_nm', wavelength_nm), ('input_diameter_mm', input_diameter_mm),
                        ('working_distance_mm', working_distance_mm), ('tolerance_pct', tolerance_pct)]:
        if not equivalents._finite(value) or value <= 0:
            raise ValueError(f'{name} must be finite and positive')
    if tolerance_pct >= 100:
        raise ValueError('tolerance_pct must be less than 100')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('limit must be between 1 and 20')
    if budget is not None and not equivalents._finite(budget):
        raise ValueError('budget must be finite')
    currency = bom.build_bom([], budget=budget, currency=currency)['currency']
    tolerance = working_distance_mm * (tolerance_pct / 100)
    candidates = _candidates(wavelength_nm, input_diameter_mm, working_distance_mm, tolerance, budget, currency)
    shortlist = nsmallest(_MAX_TRACES, candidates, key=lambda item: item[:3])
    source = {'type': 'collimated', 'beam_diameter_mm': input_diameter_mm}
    matches = []
    for _, price, pid, part in shortlist:
        trace = optics.simulate([{'part': part}], wavelength_nm, source, focus='best')
        if trace.get('error') or trace['afocal'] or trace['rays_vignetted'] or trace['output_direction'] != '+z':
            continue
        if not all(equivalents._finite(trace.get(k)) for k in (
                'efl_mm', 'paraxial_image_distance_mm', 'image_distance_mm', 'spot_rms_radius_um',
                'spot_max_radius_um', 'image_space_na', 'airy_radius_um')):
            continue
        distance = trace['image_distance_mm']
        paraxial = trace['paraxial_image_distance_mm']
        # A minimum at a search endpoint may just be a better focus beyond it.
        if math.isclose(abs(paraxial - distance), _focus_window(paraxial)):
            continue
        error = abs(distance - working_distance_mm) / working_distance_mm * 100
        if distance <= 0 or error > tolerance_pct:
            continue
        matches.append(((trace['spot_rms_radius_um'], error, price, pid), part, trace))

    results = []
    for (rms, error, _, pid), part, trace in nsmallest(limit, matches, key=lambda item: item[0]):
        results.append({
            'part_id': pid, 'elements': [{'part_id': pid, 'gap_before_mm': 0., 'flipped': False}],
            'source': source, 'wavelength_nm': wavelength_nm,
            'clear_aperture_mm': part['lens']['clear_aperture_mm'],
            'image_distance_mm': trace['image_distance_mm'],
            'working_distance_mm': trace['image_distance_mm'], 'working_distance_error_pct': error,
            'spot_rms_radius_um': rms, 'airy_radius_um': trace['airy_radius_um'], 'ray_trace': trace,
            'lens_bom': bom.build_bom([pid], budget=budget, currency=currency),
        })
    return {
        'requirements': dict(wavelength_nm=wavelength_nm, input_diameter_mm=input_diameter_mm,
                             working_distance_mm=working_distance_mm, tolerance_pct=tolerance_pct,
                             budget=budget, currency=currency),
        'results': results, 'ray_checked': len(shortlist),
        'limits': [
            f'Catalog orientation, recorded clear apertures only. At most {_MAX_TRACES} nearest paraxial '
            'back foci traced; not exhaustive.',
            'Working distance is rear vertex to minimum geometric RMS spot for a centered, collimated '
            'circular pupil in air. Clipped rays and minima at the focus search bounds disqualify a lens.',
            'Ranked by RMS radius, then absolute distance error and price. Airy radius and diffraction_limited '
            'flag are only comparisons, not a PSF or Gaussian model.',
            'Verify coating transmission, alignment, mechanical clearances and availability. Budget covers the lens only.',
        ],
    }
