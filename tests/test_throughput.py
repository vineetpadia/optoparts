import json
import math

import pytest

from optoparts import store
from optoparts.throughput import spectral_stack


def _curve(samples, **metadata):
    return {"kind": "vendor_reference_curve", "vendor_measurement": False,
            "columns": ["wavelength_nm", "transmission_percent"], "samples": samples,
            "source": {"sha256": "test-digest"}, "warnings": ["Reference only"], **metadata}


def test_catalog_stack():
    report = spectral_stack(["midopt:BP470", "midopt:BP500"], [470, 469, 470])
    first, gap, repeated = report["results"]
    assert first == repeated
    assert first["status"] == "ok"
    assert first["transmission_fraction"] == pytest.approx(0.96865 * 0.8522)
    assert [c["status"] for c in first["contributions"]] == ["exact", "exact"]
    assert gap["status"] == "unknown" and gap["transmission_fraction"] is None
    assert gap["contributions"][0]["reason"] == "gap_too_large"
    assert gap["contributions"][1]["status"] == "exact"
    source = report["provenance"][0]
    assert source["kind"] == "vendor_reference_curve"
    assert source["source"]["url"].startswith("https://midopt.com/") and source["warnings"]
    assert report["assumptions"] and report["max_gap_nm"] == 1.0


def test_interpolate_each_filter_before_multiplying(monkeypatch):
    curves = {
        "a": _curve([[500, 0], [501, 100]], kind="vendor_spectra_viewer", vendor_measurement=True, curve_id=7),
        "b": _curve([[500, 80], [501, 40]]),
    }
    monkeypatch.setattr(store, "spectrum", curves.get)
    report = spectral_stack(["a", "b", "a"], [500.25, 500, 501])
    middle, left, right = report["results"]
    assert [c["part_id"] for c in middle["contributions"]] == ["a", "b", "a"]
    assert all(c["status"] == "interpolated" and c["sample_wavelengths_nm"] == [500, 501]
               for c in middle["contributions"])
    assert middle["transmission_fraction"] == pytest.approx(0.25 * 0.70 * 0.25)
    assert left["transmission_fraction"] == 0 and right["transmission_fraction"] == 0.4
    assert report["provenance"][0]["vendor_measurement"] is True
    assert report["provenance"][0]["curve_id"] == 7
    assert report["provenance"][1]["warnings"] == ["Reference only"]


def test_bracket_width_and_no_extrapolation(monkeypatch):
    monkeypatch.setattr(store, "spectrum", lambda pid: _curve([[500, 80], [502, 60]]))
    rows = spectral_stack(["a"], [499.99, 500.01, 501, 502.01])["results"]
    assert [r["contributions"][0]["reason"] for r in rows] == [
        "out_of_range", "gap_too_large", "gap_too_large", "out_of_range"]
    assert spectral_stack(["a"], [501], max_gap_nm=2)["results"][0]["transmission_fraction"] == 0.7
    exact, between = spectral_stack(["a"], [500, 501], max_gap_nm=0)["results"]
    assert exact["transmission_fraction"] == 0.8 and between["transmission_fraction"] is None


def test_decimal_gap_limit_is_inclusive(monkeypatch):
    monkeypatch.setattr(store, "spectrum", lambda pid: _curve([[500, 80], [500.1, 60]]))
    row = spectral_stack(["a"], [500.05], max_gap_nm=0.1)["results"][0]
    assert row["transmission_fraction"] == pytest.approx(0.7)


@pytest.mark.parametrize("bad", [-0.001, 100.01, math.nan, math.inf, -math.inf, None, True, "40"])
def test_bad_point_is_not_clipped_or_skipped(monkeypatch, bad):
    curve = _curve([[500, 70], [500.5, bad], [501, 80]])
    monkeypatch.setattr(store, "spectrum", lambda pid: curve)
    report = spectral_stack(["a"], [500, 500.25, 500.5, 500.75, 501])
    assert [r["transmission_fraction"] for r in report["results"]] == [0.7, None, None, None, 0.8]
    for row in report["results"][1:4]:
        assert row["status"] == "unknown"
        assert row["contributions"][0]["reason"] == "anomalous_transmission"
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("curve,reason", [
    (None, "missing_spectrum"),
    (_curve([]), "missing_samples"),
    (_curve([[500, 80]], kind="digitized_catalog_plot"), "unsupported_source"),
    (_curve([[500, 80]], columns=["wavelength_nm", "reflection_percent"]), "not_transmission_percent"),
    (_curve([[500, 2]], columns=["wavelength_nm", "optical_density"]), "not_transmission_percent"),
    (_curve([[500, 80], [500, 60]]), "invalid_wavelength_grid"),
    (_curve([[500, 80], [math.nan, 60]]), "invalid_wavelength_grid"),
])
def test_unknown_even_with_zero_transmission_elsewhere(monkeypatch, curve, reason):
    monkeypatch.setattr(store, "spectrum", {"a": _curve([[500, 0]]), "b": curve}.get)
    row = spectral_stack(["a", "b"], [500])["results"][0]
    assert row["transmission_fraction"] is None and row["status"] == "unknown"
    assert row["contributions"][1]["reason"] == reason


@pytest.mark.parametrize("parts,wavelengths,gap", [
    ([], [500], 1), ("a", [500], 1), ([" "], [500], 1), (["a"], [], 1),
    (["a"], [0], 1), (["a"], [math.inf], 1), (["a"], [True], 1),
    (["a"], [500], -1), (["a"], [500], math.nan), (["a"], [500], math.inf),
])
def test_invalid_request(parts, wavelengths, gap):
    with pytest.raises(ValueError):
        spectral_stack(parts, wavelengths, gap)
