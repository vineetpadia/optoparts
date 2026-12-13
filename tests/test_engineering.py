import json

import pytest

from optoparts import store
from optoparts.engineering import fields, normalize, search_specs


def part(pid):
    vendor, sku = pid.split(":")
    return json.loads((store.PARTS_DIR / vendor / (sku.replace("/", "_") + ".json")).read_text())


def test_motion_units_and_qualifiers():
    stage = part("zaber:X-BLQ0070-E01")
    attrs = stage["component"]["attributes"]
    assert attrs["max_speed_m_s"] == 1.1 and attrs["repeatability_um"] == "<10"
    specs = normalize(stage)
    assert specs["travel_mm"] == 70 and specs["max_speed_mm_s"] == 1100
    assert specs["repeatability_upper_um"] == 10 and specs["accuracy_um"] == 200
    assert "repeatability_um" not in specs
    assert stage == part(stage["id"])
    angular = normalize(part("zaber:X-GSM40-E03"))
    assert angular["repeatability_upper_deg"] == 0.005
    assert not {"repeatability_upper_um", "travel_mm", "travel_deg"} & angular.keys()


def test_travel_aliases_do_not_flatten_axes():
    for pid in ("pi:A-121.050", "owis:31.033.0050", "standa:8MVT390-50-B60-LEN4"):
        assert normalize(part(pid))["travel_mm"] == 50
    assert "travel_mm" not in normalize(part("pi:V-731.096111"))  # 205 × 205
    xyz = normalize(part("holmarc:XYZCTS50"))
    assert "travel_mm" not in xyz
    assert [xyz[f"travel_{axis}_mm"] for axis in "xyz"] == [10, 5, 5]


def test_supported_diameter_not_body_or_aperture_or_generic_size():
    mount = normalize(part("edmund:64-560"))
    assert mount["diameter_mm"] == 45 and mount["clear_aperture_mm"] == 22
    assert mount["optic_diameter_mm"] == 25
    assert "optic_diameter_min_mm" not in normalize(part("edmund:58-850"))  # optic size
    assert "diameter_mm" not in normalize(part("edmund:11-297"))  # rectangular mirror
    ambiguous = {"category": "optomechanics", "component": {"attributes": {"optic_diameter_mm": "1/2"}}}
    assert normalize(ambiguous) == {}
    for pid in ("edmund:13-787", "optosigma:LHG-25.4"):
        dual = normalize(part(pid))
        assert {dual["optic_diameter_mm"], dual["alternate_optic_diameter_mm"]} == {25, 25.4}
        assert "optic_diameter_min_mm" not in dual and "optic_diameter_max_mm" not in dual
    adjustable = normalize(part("optosigma:LHA-25"))
    assert adjustable["optic_diameter_min_mm"] == 5 and adjustable["optic_diameter_max_mm"] == 25.4
    assert "optic_diameter_mm" not in adjustable
    assert normalize(part("optosigma:ALHN-25-3"))["optic_thickness_min_mm"] == 0


def test_lens_quantities_and_ranges_stay_distinct():
    negative = normalize(part("optosigma:SLB-25-35N"))
    assert negative["efl_mm"] == -35 and negative["bfl_mm"] == -36.3
    assert normalize(part("edmund:34-520"))["efl_mm"] == 177.8  # not parent focal length
    assert normalize(part("mitutoyo:375-031"))["numerical_aperture"] == 0.03
    assert normalize(part("optosigma:EPL-10"))["numerical_aperture"] == 0.3
    assert normalize(part("edmund:15-870"))["magnification_x"] == 0.345
    assert normalize(part("computar:TEC-M03110MP"))["magnification_x"] == 0.3
    zoom = normalize(part("computar:A3Z2812CS-MPWIR"))
    assert zoom["focal_length_min_mm"] == 2.8 and zoom["focal_length_max_mm"] == 8.5
    assert "efl_mm" not in zoom and "working_distance_min_mm" not in zoom
    variable = normalize(part("moritex:MML015-HR130VI"))
    assert variable["numerical_aperture_min"] == 0.005 and variable["numerical_aperture_max"] == 0.013
    assert "numerical_aperture" not in variable
    minimum = normalize(part("computar:F1628-MPT-R"))
    assert minimum["working_distance_min_mm"] == 150 and "working_distance_mm" not in minimum
    assert "working_distance_mm" not in normalize(part("edmund:75-365"))  # 0.17–0.23


def test_filter_fields_preserve_distinctions():
    nominal = normalize(part("semrock:AF01-504/24-25"))
    assert nominal["nominal_bandwidth_nm"] == 24 and "bandwidth_nm" not in nominal
    bp = normalize(part("z-optics:FIL01000-10-90-5"))
    assert bp["center_wavelength_nm"] == 1000 and bp["bandwidth_nm"] == 10
    assert bp["blocking_od"] == 5 and "optical_density" not in bp
    assert normalize(part("andover:010ABND-25"))["optical_density"] == 0.1
    edge = normalize(part("optosigma:LOPF-25C-1020"))
    assert edge["cut_wavelength_nm"] == 1057 and "center_wavelength_nm" not in edge
    assert "optical_density" not in edge and "blocking_od" not in edge  # average OD


@pytest.mark.parametrize("value", [True, False, "±2", "1-2", "1 mm", "<=1", "1/2", "", float("inf"), float("nan")])
def test_ambiguous_or_invalid_sources_omitted(value):
    attrs = {"travel_mm": value, "repeatability_um": value, "measuring_range_mm": 5}
    assert normalize({"category": "optomechanics", "component": {"attributes": attrs}}) == {}


def test_conflicting_aliases_do_not_choose_one():
    attrs = {"NA": 0.5, "numerical_aperture": 0.4, "fiber_na": 0.22}
    assert normalize({"category": "objective", "component": {"attributes": attrs}}) == {}


def test_search_is_inclusive_requires_every_field_and_keeps_summary(monkeypatch):
    records = tuple(map(part, ["optosigma:EPL-10", "edmund:75-365", "edmund:18-402",
                               "moritex:MML015-HR130VI", "computar:TEC-M03110MP"]))
    monkeypatch.setattr(store, "load_all", lambda: records)
    constraints = {"numerical_aperture": {"min": 0.023}, "working_distance_mm": {"min": 6.4, "max": 111}}
    report = search_specs(constraints, limit=1)
    assert report == {"total": 3, "results": [{**store.summary(records[2]), "specs": normalize(records[2])}]}
    assert search_specs(constraints, category="objective", limit=0) == {"total": 2, "results": []}
    one = search_specs(constraints, category="objective", vendor="OpToSiGmA")
    assert one["total"] == 1 and one["results"][0]["id"] == records[0]["id"]
    assert search_specs({"efl_mm": {"min": 20, "max": 20}})["total"] == 1
    assert search_specs({"numerical_aperture": {"max": 0.01}}) == {"total": 0, "results": []}
    json.dumps(report, allow_nan=False)


def test_full_store_search_and_field_discovery():
    descriptions = fields()
    assert "<" in descriptions.pop("repeatability_upper_um")
    assert "repeatability_upper_um" in fields()
    report = search_specs({"travel_mm": {"min": 25}, "repeatability_upper_um": {"max": 1}}, vendor="zaber")
    assert report["total"] >= len(report["results"]) > 0
    for row in report["results"]:
        specs = row["specs"]
        assert specs.keys() <= fields().keys()
        assert specs["travel_mm"] >= 25 and specs["repeatability_upper_um"] <= 1


@pytest.mark.parametrize("constraints", [None, [], {}, {"unknown": {"min": 1}}, {"efl_mm": None},
                                         {"efl_mm": {}}, {"efl_mm": {"min": 1, "lte": 2}},
                                         {"efl_mm": {"min": 2, "max": 1}}])
def test_malformed_constraints(constraints):
    with pytest.raises(ValueError):
        search_specs(constraints)


@pytest.mark.parametrize("bound", [None, True, "5", [], float("inf"), float("-inf"), float("nan"), 10**400])
def test_finite_numeric_bounds_only(bound):
    with pytest.raises(ValueError, match="finite"):
        search_specs({"working_distance_mm": {"min": bound}})


@pytest.mark.parametrize("key", ["vendor", "category"])
def test_invalid_filters(key):
    with pytest.raises(ValueError, match=key):
        search_specs({"travel_mm": {"min": 1}}, **{key: 1})


@pytest.mark.parametrize("limit", [-1, True, 1.5, "2", None])
def test_invalid_limit(limit):
    with pytest.raises(ValueError, match="limit"):
        search_specs({"efl_mm": {"min": -10}}, limit=limit)
