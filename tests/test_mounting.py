import json

import pytest

from optoparts import compatibility, store
from optoparts.mounting import check_mounting_chain


CHAIN = ["optosigma:SLB-25-100P", "edmund:13-787", "edmund:72-761", "edmund:58-970",
         "standa:3BP120", "standa:1B-ALE-10-20-015-BL"]


def test_real_chain_reports_each_interface_without_certifying_assembly():
    # Each of holder centerline, post length and post holder length is 25.4 mm.
    # Even their sum is not an established installed height.
    report = check_mounting_chain([pid.lower() for pid in CHAIN], beam_height_mm=76.2)
    assert report["status"] == "unknown"
    assert report["part_ids"] == CHAIN
    assert report["roles"] == ["optic", "holder", "post", "post_holder", "base", "breadboard"]
    assert not report["missing_roles"]
    assert [(row["from_id"], row["to_id"]) for row in report["checks"]] == list(zip(CHAIN, CHAIN[1:]))
    optic, thread, diameter, base, board = report["checks"]
    assert optic["diameter_match"] is True and optic["status"] == "unknown"
    assert "component.attributes.optic_thickness_max_mm" in optic["missing"]
    assert thread["status"] == "thread_designation_match"
    assert thread["evidence"] == {"post_thread": "M4", "stud": "M4"}
    assert "gender" in thread["limits"]
    assert diameter["evidence"] == {"diameter_mm": 12.7, "post_diameter_mm": None}
    assert base["evidence"]["base_thread"] == "M6 x 1"
    assert all(row["status"] == "unknown" and row["missing"] for row in (diameter, base, board))
    height = report["beam_height"]
    assert height["target_mm"] == 76.2 and height["status"] == "unknown"
    assert height["evidence"] == {CHAIN[1]: {"centerline_height_mm": 25.4}}
    assert "insertion" in str(height["missing"])
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("holder, expected", [("optosigma:LHF-25S", "dimensions_match"),
                                              ("optosigma:LHF-25", "incompatible")])
def test_lens_result_is_the_existing_dimension_check_only(holder, expected):
    report = check_mounting_chain([CHAIN[0], holder])
    row, = report["checks"]
    assert row["status"] == expected
    assert compatibility.check(store.get(CHAIN[0]), store.get(holder)).items() <= row.items()
    assert report["status"] == ("unknown" if expected == "dimensions_match" else "incompatible")
    assert report["missing_roles"] == ["post", "post_holder", "base", "breadboard"]
    assert report["beam_height"]["status"] == "not_requested"


@pytest.mark.parametrize("holder, post", [("edmund:17-716", "edmund:72-781"),
                                          ("edmund:64-560", "edmund:72-791"),
                                          ("edmund:64-560", "edmund:72-771")])
def test_discrete_thread_designations_including_fractional_inches(holder, post):
    report = check_mounting_chain([holder, post])
    assert report["checks"][0]["status"] == "thread_designation_match"
    assert report["status"] == "unknown"


@pytest.mark.parametrize("post", ["edmund:72-771", "edmund:72-781", "edmund:15-845"])
def test_direct_thread_conflict_overrides_unknown_links_and_height(post):
    report = check_mounting_chain([*CHAIN[:2], post, *CHAIN[3:]], 100)
    assert report["status"] == "incompatible"
    assert report["checks"][1]["status"] == "incompatible"
    assert "M4" in report["checks"][1]["reasons"][0]
    assert report["checks"][-1]["status"] == report["beam_height"]["status"] == "unknown"


def test_no_default_pitch_or_wrong_side_threads():
    row, = check_mounting_chain([CHAIN[1], "edmund:15-839"])["checks"]
    assert row["evidence"] == {"post_thread": "M4", "top_thread": "M4 x 0.7"}
    assert row["status"] == "unknown" and "pitch" in str(row["missing"])
    # The pedestal bottom is M6 x 1; it is not the holder-facing thread.
    row, = check_mounting_chain(["edmund:64-560", "edmund:15-839"])["checks"]
    assert row["status"] == "incompatible"
    # M29 P0.75 is not identified as a post interface.
    row, = check_mounting_chain(["optosigma:LHF-M29-25", CHAIN[2]])["checks"]
    assert row["status"] == "unknown" and "post_thread" in str(row["missing"])


def test_body_diameter_is_not_an_accepted_post_diameter():
    assert store.get("standa:3PH-100")["component"]["diameter_mm"] == 24
    row, = check_mounting_chain([CHAIN[2], "standa:3PH-100"])["checks"]
    assert row["status"] == "unknown" and "accepted post diameter" in str(row["missing"])


@pytest.mark.parametrize("accepted, expected", [(12.7, "diameter_match"), (16, "incompatible")])
def test_only_an_explicit_accepted_diameter_can_resolve_post_fit(monkeypatch, accepted, expected):
    # Exercise the explicit input contract in isolation; the real holders lack this field.
    post, holder = map(store.get, CHAIN[2:4])
    component = holder["component"]
    attrs = {**component["attributes"], "post_diameter_mm": accepted}
    records = (post, {**holder, "component": {**component, "attributes": attrs}})
    monkeypatch.setattr(store, "load_all", lambda: records)
    row, = check_mounting_chain(CHAIN[2:4])["checks"]
    assert row["status"] == expected


def test_mirror_mount_post_evidence_does_not_imply_lens_fit():
    report = check_mounting_chain([CHAIN[0], "edmund:13-590", CHAIN[2]])
    lens, thread = report["checks"]
    assert lens["status"] == "unknown" and lens["reasons"]
    assert thread["status"] == "thread_designation_match"


def test_skipped_or_reversed_interfaces_are_not_silently_reordered():
    report = check_mounting_chain([CHAIN[1], CHAIN[0], CHAIN[2]])
    assert all(row["status"] == "unknown" and row["reasons"] for row in report["checks"])
    assert report["status"] == "unknown"


@pytest.mark.parametrize("ids", [[], CHAIN[:1], CHAIN + CHAIN[:1], CHAIN[0], ["", CHAIN[1]], [None, CHAIN[1]]])
def test_invalid_chain(ids):
    with pytest.raises(ValueError, match="part_ids"):
        check_mounting_chain(ids)


@pytest.mark.parametrize("height", [0, -1, True, "25", float("inf"), float("nan")])
def test_invalid_height(height):
    with pytest.raises(ValueError, match="beam_height_mm"):
        check_mounting_chain(CHAIN, height)


def test_unknown_part():
    with pytest.raises(ValueError, match="unknown part"):
        check_mounting_chain([CHAIN[0], "missing:part"])
