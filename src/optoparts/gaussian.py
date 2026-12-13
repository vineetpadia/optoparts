"""Paraxial ABCD propagation of circular Gaussian beams in air."""
from __future__ import annotations

import math


def _number(value: object, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    try:
        value = float(value)
    except OverflowError:
        raise ValueError(f"{name} is out of range") from None
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if positive and value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _magnitude(value: complex, name: str) -> float:
    return _number(math.hypot(value.real, value.imag), name, positive=True)


def propagate(wavelength_nm: float, waist_radius_mm: float, elements: list[dict],
              m2: float = 1.0, waist_z_mm: float = 0.0, output_z_mm: float | None = None) -> dict:
    """Propagate a 1/e² intensity radius along +z. All z coordinates are absolute.

    Supply lenses in nondecreasing z_mm order with signed, nonzero efl_mm and
    optional clear_aperture_mm (diameter). The incident waist may be downstream
    of the first lens, describing a converging input. Output defaults to the
    last lens plane, or the input waist for free space alone.

    The returned waist is that of the outgoing beam, possibly virtual (before
    the last lens). Divergence is the far-field half-angle. For M² > 1 use an
    equivalent Gaussian envelope with constant beam parameter product M² λ/π.
    Each clipped_fraction estimates the fraction of incident power outside a
    centered circular aperture. The aperture_margin_mm is the aperture radius
    minus the beam radius. Both are None if the aperture is unknown. Clipping
    estimates are independent and do not change the propagated envelope.
    """
    wavelength_nm = _number(wavelength_nm, "wavelength_nm", positive=True)
    waist_radius_mm = _number(waist_radius_mm, "waist_radius_mm", positive=True)
    z = _number(waist_z_mm, "waist_z_mm")
    m2 = _number(m2, "m2")
    if m2 < 1:
        raise ValueError("m2 must be at least 1")
    if not isinstance(elements, list):
        raise ValueError("elements must be a list of lenses")

    # Propagate the complex ray (height, slope) by real ABCD matrices.
    # q = height / slope starts at i*z_R; |height| = w, |slope| = divergence.
    bpp = _number(wavelength_nm * 1e-6 * m2 / math.pi, "beam parameter product", positive=True)
    height = complex(waist_radius_mm)
    slope = complex(0, -bpp / waist_radius_mm)
    lenses = []
    for i, lens in enumerate(elements):
        name = f"elements[{i}]"
        if not isinstance(lens, dict):
            raise ValueError(f"{name} must be a lens dictionary")
        lens_z = _number(lens.get("z_mm"), f"{name}.z_mm")
        f = _number(lens.get("efl_mm"), f"{name}.efl_mm")
        if f == 0:
            raise ValueError(f"{name}.efl_mm must be nonzero")
        if i and lens_z < z:
            raise ValueError("elements must be in nondecreasing z_mm order")

        height += (lens_z - z) * slope  # free space: [[1, d], [0, 1]]
        z = lens_z
        radius = _magnitude(height, "beam_radius_mm")
        aperture = lens.get("clear_aperture_mm")
        clipped = margin = None
        if aperture is not None:
            aperture = _number(aperture, f"{name}.clear_aperture_mm", positive=True)
            margin = aperture / 2 - radius
            ratio = (aperture / 2) / radius
            clipped = math.exp(-2 * ratio * ratio)
        lenses.append({"z_mm": z, "efl_mm": f, "beam_radius_mm": radius,
                       "clear_aperture_mm": aperture, "aperture_margin_mm": margin,
                       "clipped_fraction": clipped})
        slope -= height / f  # thin lens: [[1, 0], [-1/f, 1]]

    output_z = z if output_z_mm is None else _number(output_z_mm, "output_z_mm")
    if lenses and output_z < z:
        raise ValueError("output_z_mm must be at or beyond the last lens")
    divergence = _magnitude(slope, "divergence")
    output = height + (output_z - z) * slope
    return {
        "wavelength_nm": wavelength_nm, "m2": m2,
        "output_z_mm": output_z, "output_radius_mm": _magnitude(output, "output_radius_mm"),
        "divergence_mrad": _number(divergence * 1000, "divergence_mrad"),
        "waist_radius_mm": _number(bpp / divergence, "waist_radius_mm", positive=True),
        "waist_z_mm": _number(z - (height / slope).real, "waist_z_mm"),
        "lenses": lenses,
        "limits": [
            "Paraxial, centered thin lenses in air; no lens thickness or aberrations.",
            "Circular 1/e² intensity radii; M² models the envelope, not the beam profile.",
            "Clipping assumes Gaussian intensity; no truncation or aperture diffraction is propagated.",
        ],
    }
