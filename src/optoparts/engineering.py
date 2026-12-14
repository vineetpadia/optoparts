"""Search explicit catalog quantities. No estimates from titles, SKUs or optical models."""
from __future__ import annotations

import math
import re

from . import store


_COMMON = {
    "diameter_mm": "Part diameter (mm), possibly a housing; excludes rectangular mirror diagonals.",
    "clear_aperture_mm": "Clear aperture (mm), not the outside diameter.",
    "efl_mm": "Effective focal length (mm), signed as cataloged; reflected EFL for OAPs.",
}
_OPTICS = {
    "bfl_mm": "Back focal length (mm).",
    "edge_thickness_mm": "Lens edge thickness (mm).",
    "numerical_aperture": "Stated numerical aperture (NA), not fiber NA or a range endpoint.",
    "numerical_aperture_min": "Minimum of stated NA range.",
    "numerical_aperture_max": "Maximum of stated NA range.",
    "magnification_x": "Stated magnification (×), not closest-focus magnification.",
    "working_distance_mm": "Single stated working distance (mm), not minimum focus or a range.",
    "working_distance_min_mm": "Minimum working distance (mm).",
    "working_distance_max_mm": "Maximum working distance (mm).",
    "focal_length_min_mm": "Lower endpoint of a focal length range (mm).",
    "focal_length_max_mm": "Upper endpoint of a focal length range (mm).",
}
_GRATING = {
    "grooves_per_mm": "Grating groove density (grooves/mm).",
    "blaze_wavelength_nm": "Grating blaze wavelength (nm), not inferred from center wavelength.",
    "blaze_angle_deg": "Grating blaze angle (degrees).",
    "incidence_angle_deg": "Catalog angle of incidence (degrees).",
}
_MECHANICS = {
    "table_width_mm": "Stage platform width (mm), not the body width.",
    "table_length_mm": "Stage platform length (mm), not the body length.",
    "load_capacity_n": "Stated load capacity (N), not necessarily a centered load.",
    "post_diameter_mm": "Accepted post diameter of a holder, clamp or collar (mm), not its body size.",
    "post_hole_depth_mm": "Post holder bore depth (mm), not a rated insertion range.",
    "centerline_height_mm": "Catalog mount centerline height (mm), not installed height above a breadboard.",
    "optical_axis_height_mm": "Optical axis height relative to the catalog datum (mm).",
    "under_head_length_mm": "Fastener length below the head (mm), not usable engagement.",
    "travel_mm": "Scalar linear travel (mm); no axis, ±, or open/closed-loop inference.",
    "travel_x_mm": "X axis travel (mm).",
    "travel_y_mm": "Y axis travel (mm).",
    "travel_z_mm": "Z axis travel (mm).",
    "travel_deg": "Scalar angular travel (degrees), not ± excursion.",
    "accuracy_um": "Linear accuracy (µm), not straightness, backlash or repeatability.",
    "max_speed_mm_s": "Maximum linear speed (mm/s).",
    "max_centred_load_n": "Maximum centred load (N).",
    "optic_diameter_mm": "First listed supported optic diameter (mm), not the mount body or generic optic size.",
    "alternate_optic_diameter_mm": "Second discrete supported optic diameter (mm), not a range.",
    "optic_diameter_min_mm": "Stated minimum supported optic diameter (mm).",
    "optic_diameter_max_mm": "Stated maximum supported optic diameter (mm).",
    "optic_thickness_min_mm": "Minimum supported optic thickness (mm).",
    "optic_thickness_max_mm": "Maximum supported optic thickness (mm).",
}
_FILTER = {
    "center_wavelength_nm": "Filter center wavelength (nm); check subtype for pass vs notch.",
    "bandwidth_nm": "Catalog filter bandwidth (nm; FWHM for bandpass), not nominal bandwidth.",
    "cut_wavelength_nm": "Filter cut wavelength (nm); check subtype for edge direction.",
}
_FIELDS = {
    **_COMMON, **_OPTICS, **_MECHANICS, **_FILTER, **_GRATING,
    "repeatability_upper_um": "Strict upper limit X in repeatability < X µm. Bounds filter X, not a measurement.",
    "repeatability_upper_deg": "Strict upper limit X in repeatability < X degrees. Bounds filter X.",
    "nominal_bandwidth_nm": "Nominal filter bandwidth (nm), not necessarily FWHM.",
    "optical_density": "Neutral-density filter OD only, not blocking OD.",
    "blocking_od": "Explicit blocking OD, not average OD or ND attenuation.",
}


def fields() -> dict:
    """Map supported constraint names to meanings and units."""
    return _FIELDS.copy()


_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")


def _number(value) -> float | None:
    # PI and Standa have decimal strings. Never extract the first number from text.
    if isinstance(value, str) and _DECIMAL.fullmatch(value.strip()):
        value = float(value)
    if type(value) not in (int, float):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


_ALIASES = {
    "travel_mm": ("travel_range_mm", "travel range (mm)"),
    "numerical_aperture": ("NA",),
    "magnification_x": ("magnification",),
    "bfl_mm": ("BFL_mm", "back_focal_length_mm"),
    "working_distance_min_mm": ("minimum_working_distance_mm", "minimum_working_distance_m"),
    "max_speed_mm_s": ("max_speed_m_s",),
}


def _read(source: dict, names: dict) -> dict:
    out = {}
    for name in names:
        values = set()
        for key in (name, *_ALIASES.get(name, ())):
            if source.get(key) is None:
                continue
            value = _number(source[key])
            if value is not None and key in ("minimum_working_distance_m", "max_speed_m_s"):
                value = _number(value * 1000)
            values.add(value)
        # Do not choose between conflicting aliases, even if only one parses.
        if len(values) == 1 and None not in values:
            out[name] = values.pop()
    return out


def _mechanics(attrs: dict, vendor: str | None) -> dict:
    out = _read(attrs, _MECHANICS)
    for unit in ("um", "deg"):
        raw = attrs.get(f"repeatability_{unit}")
        if isinstance(raw, str) and raw.startswith("<"):
            bound = _number(raw[1:])
            if bound is not None and bound > 0:
                out[f"repeatability_upper_{unit}"] = bound

    # Edmund's 25/25.4 means two choices, not a continuous interval.
    diameter = attrs.get("optic_diameter_mm")
    if vendor == "edmund" and isinstance(diameter, str) and diameter.count("/") == 1:
        first, second = map(_number, diameter.split("/"))
        if (first or 0) > 0 and (second or 0) > 0 and attrs.get("alternate_optic_diameter_mm") is None:
            out.update(optic_diameter_mm=first, alternate_optic_diameter_mm=second)
    return out


def normalize(part: dict) -> dict:
    """Return a flat field-to-number mapping for a full store record, omitting unknowns."""
    category = part.get("category")
    key = category if category in ("lens", "mirror", "waveplate") else "component"
    spec = part.get(key) or {}
    attrs = spec.get("attributes") or {}
    out = _read(spec, _COMMON)
    if category == "mirror" and spec.get("outline") == "rectangular":
        out.pop("diameter_mm", None)
    if category == "optomechanics":
        out.update(_mechanics(attrs, part.get("vendor")))
    elif category in ("lens", "catalog-lens", "asphere", "cylindrical-lens", "imaging-lens", "objective"):
        out.update(_read(spec if category == "lens" else attrs, _OPTICS))
    elif category in ('grating', 'beamsplitter'):
        out.update(_read(attrs, _GRATING))
    elif category == "filter":
        out.update(_read(spec, _FILTER))
        out["nominal_bandwidth_nm"] = _number(attrs.get("nominal_bandwidth_nm"))
        out["blocking_od"] = _number(attrs.get("blocking_OD"))
        if spec.get("subtype", "").lower() in ("nd-absorptive", "nd-metallic", "nd-reflective", "neutral-density"):
            out["optical_density"] = _number(spec.get("optical_density"))

    return {name: value for name, value in out.items() if value is not None}


def _validate(constraints: dict) -> dict:
    if not isinstance(constraints, dict) or not constraints:
        raise ValueError("constraints must be a non-empty dictionary")
    ranges = {}
    for name, bounds in constraints.items():
        if name not in _FIELDS:
            raise ValueError(f"unknown specification {name!r}; see fields()")
        if not isinstance(bounds, dict) or not bounds or bounds.keys() - {"min", "max"}:
            raise ValueError(f"{name}: provide min and/or max only")
        for value in bounds.values():
            if type(value) not in (int, float) or _number(value) is None:
                raise ValueError(f"{name}: bounds must be finite numbers")
        low, high = bounds.get("min", -math.inf), bounds.get("max", math.inf)
        if low > high:
            raise ValueError(f"{name}: min exceeds max")
        ranges[name] = low, high
    return ranges


def search_specs(constraints: dict[str, dict[str, float]], category: str | None = None,
                 vendor: str | None = None, limit: int = 20) -> dict:
    """AND inclusive min/max tests on fields(). Missing values never match.

    Returns total before limiting and store summaries with a ``specs`` mapping.
    Active offers precede spec-only records; order by ID, not cross-currency price.
    """
    ranges = _validate(constraints)
    if type(limit) is not int or limit < 0:
        raise ValueError("limit must be a non-negative integer")
    for key, value in (("category", category), ("vendor", vendor)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{key} must be a string or None")
    matches = []
    for part in store.load_all():
        if category is not None and part["category"] != category:
            continue
        if vendor is not None and part["vendor"].casefold() != vendor.casefold():
            continue
        specs = normalize(part)
        if all(name in specs and low <= specs[name] <= high for name, (low, high) in ranges.items()):
            matches.append((part, specs))
    matches.sort(key=lambda match: (not match[0].get("offer"), match[0]["id"]))
    results = [{**store.summary(part), "specs": specs} for part, specs in matches[:limit]]
    return {"total": len(matches), "results": results}
