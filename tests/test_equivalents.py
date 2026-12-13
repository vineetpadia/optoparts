import json

import pytest

from optoparts import store
from optoparts.equivalents import find_equivalents


def part(pid):
    vendor, sku = pid.split(":")
    return json.loads((store.PARTS_DIR / vendor / f"{sku}.json").read_text())


def lens(pid, focal=-100, diameter=12.7, **spec):
    return {"id": pid, "vendor": pid.split(":")[0], "title": pid, "category": "catalog-lens",
            "component": {"subtype": "plano-concave", "efl_mm": focal, "diameter_mm": diameter, **spec}}


def test_cross_supplier_real_records_and_missing_evidence(monkeypatch):
    records = list(map(part, ["unice:UB1676K", "thorlabs:LA1509-A", "optosigma:SLB-25-100P", "newport:KPX094-C"]))
    monkeypatch.setattr(store, "load_all", lambda: records)
    report = find_equivalents("Thorlabs:la1509-a")
    ref = report["reference"]
    assert ref["id"] == "thorlabs:LA1509-A"
    assert report["total"] == 2
    first, second = report["results"]
    assert first["id"] == "newport:KPX094-C" and first["url"]
    assert first["deltas"]["efl_mm"] == pytest.approx(first["efl_mm"] - ref["efl_mm"])
    assert first["deltas"]["bfl_mm"] == pytest.approx(first["bfl_mm"] - ref["bfl_mm"])
    assert "coating_bands" in first["differences"]
    assert second["id"] == "unice:UB1676K" and second["spec_only"]
    assert second["deltas"]["bfl_mm"] is None and "lens_type" in second["differences"]
    assert {"bfl_mm", "edge_thickness_mm", "coating", "spectral_range"} <= set(second["missing"])
    assert second["spectral_status"] == "unknown"
    assert find_equivalents(ref["id"], diameter_tolerance_mm=0.4)["total"] == 3
    assert find_equivalents(ref["id"], wavelength_nm=532)["results"] == [dict(first, spectral_status="in_listed_range")]
    json.dumps(report, allow_nan=False)


def test_signed_inclusive_bounds_and_ranking_before_limit(monkeypatch):
    records = [lens("other:z"), lens("src:one"), lens("SRC:two"), lens("other:a"),
               lens("third:edge", -105, 12.8), lens("third:less", -95), lens("third:wide", -100, 12.801),
               lens("third:long", -105.01), lens("third:positive", 100), lens("third:zero", 0)]
    monkeypatch.setattr(store, "load_all", lambda: records)
    report = find_equivalents("src:one", diameter_tolerance_mm=0.1, limit=1)
    assert report["total"] == 4 and len(report["results"]) == 1
    assert report["results"][0]["id"] == "other:a"
    assert find_equivalents("src:one", 0, limit=0)["total"] == 2
    assert find_equivalents("src:one", limit=0)["results"] == []
    edge = find_equivalents("src:one", 5, 0.1)["results"][-1]
    assert edge["id"] == "third:edge" and edge["efl_error_pct"] == 5
    assert edge["deltas"]["efl_mm"] == -5 and edge["deltas"]["diameter_mm"] == 0.1
    wide = find_equivalents("src:one", 250, 10)
    assert wide["total"] == 6 and all(r["efl_mm"] < 0 for r in wide["results"])


def test_matching_form_preferred_over_exact_power_different_form(monkeypatch):
    source = lens("src:ref", subtype="bi-concave")
    other = lens("alt:plano")
    similar = lens("alt:bi", -101, subtype="biconcave")
    monkeypatch.setattr(store, "load_all", lambda: [source, other, similar])
    report = find_equivalents("src:ref", limit=1)
    assert report["total"] == 2 and report["results"][0]["id"] == "alt:bi"


def test_identical_nominals_still_approximate_and_edge_not_center(monkeypatch):
    attrs = {"BFL_mm": -102, "edge_thickness_mm": 5, "design_wavelength_nm": 632.8}
    source = lens("src:ref", attributes=attrs, material="BK7", clear_aperture_mm=11)
    same = lens("alt:same", attributes=attrs, material="BK7", clear_aperture_mm=11)
    other = lens("alt:change", attributes={"bfl_mm": -103, "design_wavelength_nm": 532},
                 thickness_mm=5, material="Silica", clear_aperture_mm=10)
    monkeypatch.setattr(store, "load_all", lambda: [source, other, same])
    report = find_equivalents("src:ref")
    exact, changed = report["results"]
    assert exact["status"] == changed["status"] == "approximate"
    assert not exact["differences"] and "drop-in" in report["limits"] and "mechanical fit" in report["limits"]
    assert set(changed["differences"]) == {"materials", "bfl_mm", "design_wavelength_nm", "clear_aperture_mm"}
    assert changed["deltas"]["bfl_mm"] == changed["deltas"]["clear_aperture_mm"] == -1
    assert changed["deltas"]["edge_thickness_mm"] is None and "edge_thickness_mm" in changed["missing"]


def test_only_explicit_intervals_or_exact_lines_for_wavelength(monkeypatch):
    ref = lens("src:ref", 100, 25, attributes={"design_wavelength_nm": 532})
    line = lens("alt:laser", 100, 25)
    line["coating"] = {"kind": "V-coat", "bands": [{"min_nm": n, "max_nm": n, "spec": "AR"} for n in (532, 1064)]}
    asphere = lens("alt:asphere", 100, 25, wavelength_range_nm=[500, 532], subtype="precision-asphere")
    asphere["category"] = "asphere"
    conflict = lens("alt:conflict", 100, 25, wavelength_range_nm=[600, 700])
    conflict["coating"] = line["coating"]
    uncoated = part("optosigma:SLB-25-100P")
    missing = lens("alt:missing", 100, 25, attributes={"coating": "VIS", "design_wavelength_nm": 532})
    monkeypatch.setattr(store, "load_all", lambda: [ref, line, asphere, conflict, uncoated, missing])
    report = find_equivalents("src:ref", wavelength_nm=532)
    assert report["reference"]["spectral_status"] == "unknown"
    assert {r["id"] for r in report["results"]} == {"alt:laser", "alt:asphere"}
    assert all(r["spectral_status"] == "in_listed_range" for r in report["results"])
    assert find_equivalents("src:ref", wavelength_nm=533)["total"] == 0
    assert find_equivalents("src:ref", wavelength_nm=650)["total"] == 0
    assert find_equivalents("src:ref", wavelength_nm=1064)["total"] == 1


def test_reject_non_rotational_or_incomplete_records(monkeypatch):
    invalid = [lens("alt:zero", 0), lens("alt:none", None), lens("alt:missing", diameter=None),
               lens("alt:rod", subtype="rod"), lens("alt:rectangle", width_mm=20),
               dict(lens("alt:cylinder"), category="cylindrical-lens"), dict(lens("alt:mirror"), category="mirror")]
    monkeypatch.setattr(store, "load_all", lambda: [lens("src:ref"), *invalid])
    assert find_equivalents("src:ref")["total"] == 0
    for record in invalid:
        with pytest.raises(ValueError, match="rotational lens"):
            find_equivalents(record["id"])
    with pytest.raises(ValueError, match="unknown part"):
        find_equivalents("no:such-part")


@pytest.mark.parametrize("name", ["diameter_tolerance_mm", "efl_tolerance_pct", "wavelength_nm", "limit"])
@pytest.mark.parametrize("bad", [-1, True, "5", float("nan"), float("inf")])
def test_invalid_arguments(name, bad):
    with pytest.raises(ValueError, match=name):
        find_equivalents("src:ref", **{name: bad})


def test_nonpositive_wavelength_and_fractional_limit():
    with pytest.raises(ValueError, match="wavelength_nm"):
        find_equivalents("src:ref", wavelength_nm=0)
    with pytest.raises(ValueError, match="limit"):
        find_equivalents("src:ref", limit=1.5)
