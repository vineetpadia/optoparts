import json

import pytest

from optoparts import store
from optoparts.compatibility import check, find_mounts


def part(pid):
    vendor, sku = pid.split(":")
    return json.loads((store.PARTS_DIR / vendor / f"{sku}.json").read_text())


@pytest.mark.parametrize("pid", ["optosigma:SLB-25-100P", "optosigma:013-1890-A55"])
def test_prescription_and_catalog_use_stated_edge_not_center(pid):
    # Both centers exceed 3 mm, but both edges are only 2 mm.
    optic = part(pid)
    result = check(optic, part("optosigma:LHF-25"))
    assert result["status"] == "incompatible"
    assert result["edge_thickness_mm"] == 2
    assert result["constraints"]["optic_thickness_min_mm"] == 3
    assert "below" in result["reasons"][0]
    assert check(optic, part("optosigma:LHF-25S"))["status"] == "dimensions_match"


def test_discrete_alternatives_are_not_tolerances_or_ranges():
    optic = part("optosigma:SLB-25-100P")
    assert check(optic, part("optosigma:LHF-25.4S"))["status"] == "incompatible"
    dual = part("optosigma:LHG-25.4")
    result = check(optic, dual)
    assert result["status"] == "dimensions_match"
    assert result["constraints"]["optic_diameters_mm"] == [25.4, 25]
    assert result["missing"] == [] and result["limits"]
    assert check(part("optosigma:SLB-25-35N"), dual)["status"] == "dimensions_match"  # 7 mm max
    compact = part("edmund:13-787")
    assert check(optic, compact)["diameter_match"] is True  # catalog says 25/25.4
    optic["lens"]["diameter_mm"] = 25.2
    for mount in (dual, compact):
        assert check(optic, mount)["status"] == "incompatible"


def test_range_holder_checks_both_dimensions():
    holder = part("optosigma:LHA-25")
    result = check(part("optosigma:SLB-25.4-100P"), holder)
    assert result["status"] == "dimensions_match"
    assert result["constraints"]["optic_diameter_max_mm"] == 25.4
    thick = check(part("optosigma:SLB-25.4-150N"), holder)
    assert thick["status"] == "incompatible"
    assert "exceeds" in thick["reasons"][0]


def test_missing_edge_does_not_hide_known_diameter_violation():
    optic = part("thorlabs:AC254-050-A")
    result = check(optic, part("optosigma:LHF-25.4S"))
    assert result["status"] == "unknown"
    assert result["missing"] == ["lens.edge_thickness_mm"]
    assert result["edge_thickness_mm"] is None
    assert check(optic, part("optosigma:LHF-25S"))["status"] == "incompatible"


def test_mount_body_is_not_an_optic_constraint():
    mount = part("edmund:64-560")  # body Ø45 x 16, accepts Ø25 up to 10 mm thick
    result = check(part("optosigma:SLB-25-100P"), mount)
    assert result["status"] == "unknown"
    assert result["missing"] == ["component.attributes.optic_thickness_min_mm"]
    assert check(part("edmund:22-488"), mount)["status"] == "incompatible"
    mirror_mount = part("optosigma:MHI-25.4")
    assert check(part("optosigma:SLB-25.4-150N"), mirror_mount)["status"] == "unknown"


def test_absent_diameter_is_not_inferred_from_width_body_or_sku():
    truncated = check(part("edmund:17-307"), part("optosigma:LHF-15S"))
    assert truncated["status"] == "unknown"
    assert truncated["missing"] == ["component.diameter_mm"]
    threaded = check(part("optosigma:SLB-25-100P"), part("optosigma:LHF-M29-25"))
    assert threaded["status"] == "unknown"
    assert "component.attributes.optic_diameter_mm" in threaded["missing"]


def test_find_mounts_uses_store_and_ranks_before_truncating(monkeypatch):
    # Small, deliberately unordered slice of the real database.
    records = tuple(map(part, ["edmund:13-787", "optosigma:LHG-25.4", "optosigma:LHF-25.4S",
                               "optosigma:MHI-25.4", "optosigma:LHF-25", "optosigma:LHF-25S",
                               "optosigma:SLB-25-100P", "thorlabs:AC254-050-A"]))
    monkeypatch.setattr(store, "load_all", lambda: records)
    report = find_mounts("optosigma:slb-25-100p", limit=2)
    assert report["total"] == 3
    assert [r["mount_id"] for r in report["results"]] == ["optosigma:LHF-25S", "optosigma:LHG-25.4"]
    assert all(r["status"] == "dimensions_match" for r in report["results"])
    unknown = find_mounts("thorlabs:AC254-050-A")
    assert unknown["total"] == 3
    assert all(r["status"] == "unknown" for r in unknown["results"])
    json.dumps([report, unknown], allow_nan=False)
    with pytest.raises(ValueError, match="unknown part"):
        find_mounts("no:part")
    with pytest.raises(ValueError, match="lens"):
        find_mounts("optosigma:LHG-25.4")
    with pytest.raises(ValueError, match="limit"):
        find_mounts("optosigma:SLB-25-100P", -1)
