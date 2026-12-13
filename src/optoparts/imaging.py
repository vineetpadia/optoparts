"""Geometric screening of fixed-magnification machine-vision lenses."""
from __future__ import annotations

import math

from . import engineering, equivalents, store


def _positive(name, value):
    if not equivalents._finite(value) or value <= 0:
        raise ValueError(f'{name} must be finite and positive')
    return value


def _exceeds(value, bound):
    # Include equality despite roundoff in pixel pitch and magnification ratios.
    return value > bound and not math.isclose(value, bound, rel_tol=1e-12)


def _mount_matches(request, designation):
    if request is None:
        return True
    if not isinstance(designation, str):
        return False
    full = designation.strip().casefold()
    base = full.partition(' (')[0]  # e.g. F-Mount (46.5mm Flange)
    wanted = request.strip().casefold()
    return wanted == full or wanted.removesuffix('-mount') == base.removesuffix('-mount')


def select_imaging_lens(sensor_width_mm: float, sensor_height_mm: float, pixels_x: int, pixels_y: int,
                        field_width_mm: float, feature_um: float | None = None, min_pixels: float = 2.0,
                        mount: str | None = None, limit: int = 5) -> dict:
    """Find catalog lenses spanning at least field_width_mm on the active sensor.

    A feature must span min_pixels on *both* axes. Report nominal full-sensor
    object fields and sampling at the listed magnification, not resolving power.
    Unknown sensor coverage is allowed but ranked after catalog size matches.
    """
    for name, value in [('sensor_width_mm', sensor_width_mm), ('sensor_height_mm', sensor_height_mm),
                        ('field_width_mm', field_width_mm), ('min_pixels', min_pixels)]:
        _positive(name, value)
    for name, value in [('pixels_x', pixels_x), ('pixels_y', pixels_y)]:
        if type(value) is not int or not equivalents._finite(value) or value <= 0:
            raise ValueError(f'{name} must be a positive integer')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('limit must be an integer between 1 and 20')
    if mount is not None and (not isinstance(mount, str) or not mount.strip()):
        raise ValueError('mount must be a nonempty string or None')

    diagonal = _positive('sensor diagonal', math.hypot(sensor_width_mm, sensor_height_mm))
    pitch_x = _positive('pixel pitch x', sensor_width_mm * 1000.0 / pixels_x)
    pitch_y = _positive('pixel pitch y', sensor_height_mm * 1000.0 / pixels_y)
    max_mag = _positive('field magnification', sensor_width_mm / field_width_mm)
    min_mag = None
    if feature_um is not None:
        _positive('feature_um', feature_um)
        min_mag = _positive('feature magnification', max(pitch_x, pitch_y) * min_pixels / feature_um)

    matches = []
    for part in store.load_all():
        if part['category'] != 'imaging-lens':
            continue
        component = part.get('component') or {}
        attrs = component.get('attributes') or {}
        if not _mount_matches(mount, attrs.get('mount')):
            continue
        # Neither a closest-focus value nor a zoom range is a fixed magnification.
        if any(attrs.get(k) is not None for k in ('magnification_min', 'magnification_max')):
            continue
        specs = engineering.normalize(part)
        mag = specs.get('magnification_x')
        if mag is None or mag <= 0 or _exceeds(mag, max_mag):
            continue
        if min_mag is not None and _exceeds(min_mag, mag):
            continue

        size = attrs.get('max_sensor_size_mm')
        if size is not None and (not equivalents._finite(size) or _exceeds(diagonal, size)):
            continue
        width, height = sensor_width_mm / mag, sensor_height_mm / mag
        # A scalar object field is not evidence of an image circle. Don't
        # propose a full horizontal field beyond the published FoV either.
        field = attrs.get('field_of_view_mm')
        if field is not None and (not equivalents._finite(field) or _exceeds(width, field)):
            continue
        sample_x, sample_y = pitch_x / mag, pitch_y / mag
        if not all(0 < v < math.inf for v in (width, height, sample_x, sample_y)):
            continue
        pixels = None
        if feature_um is not None:
            pixels = _positive('pixels per feature', feature_um / max(sample_x, sample_y))
        offer = part.get('offer') or {}
        matches.append({
            'part_id': part['id'], 'title': part.get('title'), 'mount': attrs.get('mount'),
            'magnification_x': mag, 'working_distance_mm': specs.get('working_distance_mm'),
            'working_distance_min_mm': specs.get('working_distance_min_mm'),
            'working_distance_max_mm': specs.get('working_distance_max_mm'),
            'wavelength_range_nm': component.get('wavelength_range_nm'),
            'sensor_coverage': 'within_catalog_limit' if size is not None else 'unknown',
            'max_sensor_size_mm': size, 'catalog_field_of_view_mm': field,
            'fov_width_mm': width, 'fov_height_mm': height,
            'object_um_per_pixel_x': sample_x, 'object_um_per_pixel_y': sample_y,
            'pixels_per_feature': pixels, 'spec_only': not offer,
            'price': offer.get('unit_price'), 'currency': offer.get('currency'),
            'price_retrieved_at': offer.get('retrieved_at'),
            'url': offer.get('url') or next((s['url'] for s in part.get('sources', [])), None),
        })

    # Avoid comparing nominal prices across currencies.
    currencies = {r['currency'] for r in matches if r['price'] is not None}
    comparable = len(currencies) == 1 and None not in currencies
    matches.sort(key=lambda r: (r['max_sensor_size_mm'] is None, -r['magnification_x'],
                                r['price'] is None, r['price'] if comparable else 0, r['part_id']))
    return {
        'requirements': dict(sensor_width_mm=sensor_width_mm, sensor_height_mm=sensor_height_mm,
                             pixels_x=pixels_x, pixels_y=pixels_y, field_width_mm=field_width_mm,
                             feature_um=feature_um, min_pixels=min_pixels, mount=mount),
        'sensor_diagonal_mm': diagonal, 'pixel_pitch_x_um': pitch_x, 'pixel_pitch_y_um': pitch_y,
        'min_magnification_x': min_mag, 'max_magnification_x': max_mag,
        'total': len(matches), 'results': matches[:limit],
        'limits': [
            'Geometric sampling only: pixels per feature uses the coarser axis. No optical resolution, '
            'MTF, distortion or contrast prediction.',
            'Full-sensor FOV assumes nominal magnification at the catalog working distance. '
            'Sensor diagonal is compared to max_sensor_size_mm; unknown means coverage is unverified. '
            'A catalog field of view bounds horizontal FOV but does not establish sensor coverage.',
            'Ranked by sensor size evidence, then tightest field, priced first (lowest price for '
            'single-currency results), then part ID. Check wavelength, mounting, vignetting and '
            'current prices with the vendor.',
        ],
    }
