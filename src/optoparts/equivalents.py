"""Cross-supplier screening by nominal lens dimensions, not interchangeability."""
from __future__ import annotations

import math
from decimal import Decimal

from . import engineering, store


# catalog-lens also contains arrays, beam expanders and cylindrical rods.
_ROUND_TYPES = {
    "plano-convex", "plano-concave", "bi-convex", "bi-concave", "biconvex", "biconcave",
    "positive-meniscus", "negative-meniscus", "meniscus", "positive-bestform", "concave",
    "achromatic-doublet", "cemented-achromat", "positive-achromatic", "negative-achromatic",
    "achromatic", "diode-laser-doublet", "spherical", "condenser", "ball", "plastic",
}
_DIMENSIONS = ("efl_mm", "diameter_mm", "bfl_mm", "edge_thickness_mm", "clear_aperture_mm",
               "design_wavelength_nm")


def _finite(value) -> bool:
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def _lens(part: dict) -> dict | None:
    category = part["category"]
    if category not in ("lens", "catalog-lens", "asphere"):
        return None
    spec = part["lens" if category == "lens" else "component"]
    if category != "asphere" and (spec.get("lens_type") or spec.get("subtype")) not in _ROUND_TYPES:
        return None
    if spec.get("width_mm") or spec.get("height_mm"):
        return None
    f, d = spec.get("efl_mm"), spec.get("diameter_mm")
    return spec if _finite(f) and f != 0 and _finite(d) and d > 0 else None


def _spectral_status(part: dict, spec: dict, wavelength_nm: float | None) -> str:
    # Unlike general store search, don't widen laser lines or fall back to
    # dispersion-model validity. A coating band is not a transmission curve.
    bands = (part.get("coating") or {}).get("bands") or []
    interval = spec.get("wavelength_range_nm")
    if not bands and not interval:
        return "unknown"
    if wavelength_nm is None:
        return "not_requested"
    if interval and not interval[0] <= wavelength_nm <= interval[1]:
        return "outside_listed_range"
    if bands and not any(b["min_nm"] <= wavelength_nm <= b["max_nm"] for b in bands):
        return "outside_listed_range"
    return "in_listed_range"


def _describe(part: dict, spec: dict, spectral_status: str) -> dict:
    row = store.summary(part)
    attrs = spec if part["category"] == "lens" else spec.get("attributes") or {}
    values = engineering.normalize(part)
    design = attrs.get("design_wavelength_nm")
    values["design_wavelength_nm"] = design if _finite(design) and design > 0 else None
    row.update({key: values.get(key) for key in _DIMENSIONS})
    row.update(vendor=part["vendor"], lens_type=spec.get("lens_type") or spec.get("subtype"),
               materials=spec.get("materials") or ([spec["material"]] if spec.get("material") else None),
               coating=row["coating"] or attrs.get("coating"), spectral_status=spectral_status)
    row["missing"] = [key for key in (*_DIMENSIONS, "materials", "coating") if row[key] is None]
    if spectral_status == "unknown":
        row["missing"].append("spectral_range")
    return row


def _form(row: dict) -> str:
    # Asphere subtypes include material and coating names. Keep those labels
    # in the comparison but group aspheres together for ranking.
    if row["category"] == "asphere":
        return "asphere"
    return row["lens_type"].replace("-", "")


def _delta(value: float, reference: float) -> Decimal:
    # Keep inclusive decimal catalog boundaries exact (e.g. 12.8 - 12.7 = 0.1).
    return Decimal(str(value)) - Decimal(str(reference))


def find_equivalents(part_id: str, efl_tolerance_pct: float = 5.0, diameter_tolerance_mm: float = 0.0,
                     wavelength_nm: float | None = None, limit: int = 10) -> dict:
    """Find approximate rotational lenses from other suppliers, including spec-only parts.

    Require the same EFL sign and inclusive nominal tolerances. A requested
    wavelength must lie in an explicit candidate coating band or catalog range
    (both if listed). The reference is reported even if its range is unknown.
    Prefer the same lens form, then smaller absolute EFL and diameter errors.
    Break ties by stated material match, completeness, offer availability and
    ID. Total precedes limiting.
    """
    for name, value in (("efl_tolerance_pct", efl_tolerance_pct), ("diameter_tolerance_mm", diameter_tolerance_mm)):
        if not _finite(value) or value < 0:
            raise ValueError(f"{name} must be finite and non-negative")
    if wavelength_nm is not None and (not _finite(wavelength_nm) or wavelength_nm <= 0):
        raise ValueError("wavelength_nm must be finite and positive")
    if type(limit) is not int or limit < 0:
        raise ValueError("limit must be a non-negative integer")
    if not isinstance(part_id, str) or not part_id.strip():
        raise ValueError("part_id must be a non-blank string")
    source = store.get(part_id)
    if source is None:
        raise ValueError(f"unknown part {part_id!r}")
    spec = _lens(source)
    if spec is None:
        raise ValueError("expected a rotational lens with nonzero efl_mm and positive diameter_mm")
    reference = _describe(source, spec, _spectral_status(source, spec, wavelength_nm))
    focal = Decimal(str(spec["efl_mm"]))
    max_efl_delta = abs(focal) * Decimal(str(efl_tolerance_pct)) / 100
    max_diameter_delta = Decimal(str(diameter_tolerance_mm))
    vendor = source["vendor"].casefold()
    hits = []
    for part in store.load_all():
        if part["vendor"].casefold() == vendor:
            continue
        candidate = _lens(part)
        if candidate is None or (candidate["efl_mm"] > 0) != (focal > 0):
            continue
        df = _delta(candidate["efl_mm"], spec["efl_mm"])
        if abs(df) > max_efl_delta or abs(_delta(candidate["diameter_mm"], spec["diameter_mm"])) > max_diameter_delta:
            continue
        spectral = _spectral_status(part, candidate, wavelength_nm)
        if wavelength_nm is not None and spectral != "in_listed_range":
            continue
        row = _describe(part, candidate, spectral)
        row["status"] = "approximate"
        row["efl_error_pct"] = float(abs(df / focal) * 100)
        row["deltas"] = {}
        row["differences"] = []
        for key in (*_DIMENSIONS, "category", "lens_type", "materials", "coating", "coating_bands", "wavelength_range_nm"):
            before, after = reference.get(key), row.get(key)
            known = before not in (None, []) and after not in (None, [])
            if key in _DIMENSIONS:
                row["deltas"][key] = float(_delta(after, before)) if known else None
            if known and before != after:
                row["differences"].append(key)
        hits.append(row)

    form = _form(reference)
    hits.sort(key=lambda row: (_form(row) != form, row["efl_error_pct"], abs(row["deltas"]["diameter_mm"]),
                               reference["materials"] is not None and row["materials"] != reference["materials"],
                               len(row["missing"]), row["spec_only"], row["id"]))
    return {
        "reference": reference, "efl_tolerance_pct": efl_tolerance_pct,
        "diameter_tolerance_mm": diameter_tolerance_mm, "wavelength_nm": wavelength_nm,
        "total": len(hits), "results": hits[:limit],
        "limits": "Approximate matches only, not verified drop-in replacements. Deltas are candidate minus "
                  "reference at catalog design conditions, not recalculated at the requested wavelength. "
                  "Listed ranges do not guarantee transmission. Verify aberrations, back focus, tolerances, "
                  "clear aperture, retention and mechanical fit separately.",
    }
