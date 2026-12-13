"""Screen round lenses against the dimensions stated for a holder's optic."""
from __future__ import annotations

import math

from . import store


_LENSES = {"lens", "catalog-lens", "asphere"}
_HOLDERS = {
    "fixed-lens-holder", "two-axis-lens-holder", "adjustable-lens-holder",
    "mini-lens-holder", "v-groove-lens-holder", "caliper-lens-holder",
    "lens-claw", "micro-lens-claw", "multi-element-lens-holder", "lens-mount", "optic-mount",
}


def _holder(part: dict) -> bool:
    return (part.get("category") == "optomechanics"
            and (part.get("component") or {}).get("subtype") in _HOLDERS)


def _mm(value, *, allow_zero=False) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    if math.isfinite(value) and (value > 0 or (allow_zero and value == 0)):
        return value
    return None


def _lens_dimensions(optic: dict) -> tuple[float | None, float | None, list[str]]:
    prescription = optic.get("category") == "lens"
    key = "lens" if prescription else "component"
    spec = optic.get(key) or {}
    attrs = spec if prescription else spec.get("attributes") or {}
    diameter = _mm(spec.get("diameter_mm"))
    edge = _mm(attrs.get("edge_thickness_mm"))
    missing = []
    if diameter is None:
        missing.append(f"{key}.diameter_mm")
    if edge is None:
        missing.append("lens.edge_thickness_mm" if prescription else "component.attributes.edge_thickness_mm")
    return diameter, edge, missing


def _diameters(attrs: dict) -> list[float]:
    # Edmund's "25/25.4" and OptoSigma's alternate are discrete, not ranges.
    primary = attrs.get("optic_diameter_mm")
    if isinstance(primary, str):
        try:
            sizes = [float(s) for s in primary.split("/")]
        except ValueError:
            return []
    else:
        sizes = [primary]
    if attrs.get("alternate_optic_diameter_mm") is not None:
        sizes.append(attrs["alternate_optic_diameter_mm"])
    return sizes if all(_mm(s) is not None for s in sizes) else []


def check(optic: dict, mount: dict) -> dict:
    """Compare two full store records. A known violation overrides missing data.

    A dimensions_match requires an exact listed diameter or an inclusive range,
    plus stated edge thickness and both thickness bounds. A one-sided bound can
    rule a lens out, but cannot establish a match. Never use body dimensions,
    optical apertures, center thickness or computed sag as substitutes.
    """
    result = {
        "optic_id": optic.get("id"), "mount_id": mount.get("id"), "status": "unknown",
        "missing": [], "reasons": [],
        "limits": "Dimensions only; verify tolerances, retention, surface clearance and usable aperture separately.",
    }
    if optic.get("category") not in _LENSES or not _holder(mount):
        result["reasons"].append("Only round lenses and lens or general optic holders are supported.")
        return result

    diameter, edge, missing = _lens_dimensions(optic)
    attrs = mount["component"].get("attributes") or {}
    sizes = _diameters(attrs)
    constraints = {"optic_diameters_mm": sizes}
    reasons = result["reasons"]

    def within(value: float | None, dimension: str) -> bool | None:
        low_key, high_key = f"optic_{dimension}_min_mm", f"optic_{dimension}_max_mm"
        low = _mm(attrs.get(low_key), allow_zero=True)
        high = _mm(attrs.get(high_key))
        constraints.update({low_key: low, high_key: high})
        for key, bound in ((low_key, low), (high_key, high)):
            if bound is None:
                missing.append(f"component.attributes.{key}")
        if value is None:
            return None
        name = "edge thickness" if dimension == "thickness" else "diameter"
        if low is not None and value < low:
            reasons.append(f"{name} {value} mm is below {low_key} = {low} mm")
            return False
        if high is not None and value > high:
            reasons.append(f"{name} {value} mm exceeds {high_key} = {high} mm")
            return False
        return True if low is not None and high is not None else None

    if sizes:
        diameter_match = diameter in sizes if diameter is not None else None
        if diameter_match is False:
            reasons.append(f"diameter {diameter} mm is not one of the listed diameters {sizes} mm")
    elif attrs.get("optic_diameter_min_mm") is not None or attrs.get("optic_diameter_max_mm") is not None:
        diameter_match = within(diameter, "diameter")
    else:
        diameter_match = None
        missing.append("component.attributes.optic_diameter_mm")
    edge_match = within(edge, "thickness")
    if False in (diameter_match, edge_match):
        result["status"] = "incompatible"
    elif diameter_match and edge_match:
        result["status"] = "dimensions_match"
    result.update(diameter_mm=diameter, edge_thickness_mm=edge, constraints=constraints,
                  diameter_match=diameter_match, edge_thickness_match=edge_match, missing=missing)
    return result


def find_mounts(part_id: str, limit: int = 10) -> dict:
    """List holders with a confirmed diameter and no known conflict, matches first.

    Unknown candidates need more thickness data. Total is before truncation.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a non-negative integer")
    optic = store.get(part_id)
    if optic is None:
        raise ValueError(f"unknown part {part_id!r}")
    if optic.get("category") not in _LENSES:
        raise ValueError(f"expected a lens, got {optic.get('category')!r}")
    diameter, edge, missing = _lens_dimensions(optic)
    hits = []
    if diameter is not None:
        for part in store.load_all():
            if not _holder(part):
                continue
            row = check(optic, part)
            if row["diameter_match"] and row["status"] != "incompatible":
                hits.append({**row, "title": part["title"]})
    hits.sort(key=lambda row: (row["status"] != "dimensions_match", len(row["missing"]), row["mount_id"]))
    return {"optic_id": optic["id"], "diameter_mm": diameter, "edge_thickness_mm": edge,
            "missing": missing, "total": len(hits), "results": hits[:limit]}
