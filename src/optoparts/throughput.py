"""Single-pass power transmission from catalog filter spectra."""
from __future__ import annotations

import math
from bisect import bisect_left
from operator import itemgetter

from . import store


def _finite(value) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _curve_error(record: dict | None) -> str | None:
    if record is None:
        return "missing_spectrum"
    if record.get("columns") != ["wavelength_nm", "transmission_percent"]:
        return "not_transmission_percent"
    if record.get("vendor_measurement") is not True and record.get("kind") != "vendor_reference_curve":
        return "unsupported_source"
    if not record.get("samples"):
        return "missing_samples"
    # An ambiguous wavelength axis cannot safely be searched. Bad percentages,
    # however, should invalidate only their own points and adjacent intervals.
    previous = 0
    for point in record["samples"]:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            return "invalid_sample"
        nm = point[0]
        if not _finite(nm) or nm <= previous:
            return "invalid_wavelength_grid"
        previous = nm
    return None


def _contribution(part_id: str, samples: list, error: str | None, nm: float, max_gap: float) -> dict:
    result = {"part_id": part_id, "status": "unknown", "transmission_fraction": None}
    if error:
        return {**result, "reason": error}
    i = bisect_left(samples, nm, key=itemgetter(0))
    if i == len(samples) or nm < samples[0][0]:
        return {**result, "reason": "out_of_range"}

    right, high = samples[i]
    exact = right == nm
    left, low = samples[i if exact else i - 1]
    result["sample_wavelengths_nm"] = [right] if exact else [left, right]
    # Compare endpoints to avoid subtraction error at decimal limits (e.g. 500.1 - 500).
    if right > left + max_gap:
        return {**result, "reason": "gap_too_large"}
    if not all(_finite(t) and 0 <= t <= 100 for t in (low, high)):
        return {**result, "reason": "anomalous_transmission"}
    percent = high if exact else low + (high - low) * ((nm - left) / (right - left))
    result.update(status="exact" if exact else "interpolated", transmission_fraction=percent / 100)
    return result


def spectral_stack(part_ids: list[str], wavelengths_nm: list[float], max_gap_nm: float = 1.0) -> dict:
    """Estimate the transmitted power fraction at each positive wavelength, in input order.

    Each occurrence of a part is a separate filter. Only vendor measurements and
    vendor reference curves with transmission in percent are eligible. The gap
    limit applies to the full interval between adjacent samples; zero disables
    interpolation. An unknown contribution makes the row's fraction None, even
    when another filter reports zero. Invalid requests raise ValueError.
    """
    if not isinstance(part_ids, list) or not part_ids or not all(
        isinstance(pid, str) and pid.strip() for pid in part_ids
    ):
        raise ValueError("part_ids must be a non-empty list of non-blank strings")
    if not isinstance(wavelengths_nm, list) or not wavelengths_nm or not all(
        _finite(nm) and nm > 0 for nm in wavelengths_nm
    ):
        raise ValueError("wavelengths_nm must be a non-empty list of positive finite numbers")
    if not _finite(max_gap_nm) or max_gap_nm < 0:
        raise ValueError("max_gap_nm must be finite and non-negative")

    curves = {}
    provenance = []
    for pid in dict.fromkeys(part_ids):
        record = store.spectrum(pid)
        error = _curve_error(record)
        record = record or {}
        curves[pid] = (record.get("samples", []), error)
        provenance.append({"part_id": pid, "kind": record.get("kind"),
                           "vendor_measurement": record.get("vendor_measurement"),
                           "curve_id": record.get("curve_id"), "source": record.get("source"),
                           "warnings": record.get("warnings", [])})

    results = []
    for nm in wavelengths_nm:
        contributions = [_contribution(pid, *curves[pid], nm, max_gap_nm) for pid in part_ids]
        fractions = [c["transmission_fraction"] for c in contributions]
        known = None not in fractions
        results.append({"wavelength_nm": nm, "status": "ok" if known else "unknown",
                        "transmission_fraction": math.prod(fractions) if known else None,
                        "contributions": contributions})
    return {
        "results": results, "provenance": provenance, "max_gap_nm": max_gap_nm,
        "assumptions": [
            "Single pass through independent filters; no interference or multiple reflections.",
            "Source angle and polarization conditions apply; no corrections or guaranteed lot performance.",
            "Measured or vendor reference transmission only; no digitized plots, OD or reflection inference.",
            "Linear interpolation between adjacent valid samples within the gap limit; no extrapolation.",
        ],
    }
