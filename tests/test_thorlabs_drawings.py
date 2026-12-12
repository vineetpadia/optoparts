"""Thorlabs drawing-parser regressions, using small synthetic pdftotext-style snippets."""
import json

import pytest

from optoparts.importers import thorlabs as T


def item(title, crumbs=("Spherical Singlet Lenses",)):
    return {"code": "X", "descriptionsWithFallbacksTL": [
        {"reviewType": "Title", "content": title},
        {"reviewType": "Breadcrumb", "content": json.dumps([[c, "/"] for c in crumbs])}]}


# Older dual-dimensioned drawing: inch value printed directly above its mm value, no units.
OLD_PCX = """\
                     0.06
       1.18           1.6
                     (REF)
        30.0
                                    0.12
                                     3.1
                                 3.04
                                R77.3
NOTES/SPECIFICATIONS:
1.   DESIGN WAVELENGTH: 587.6nm
2.   FOCAL LENGTH: f=149.5mm ± 1%
3.   BACK FOCAL LENGTH(REF): bf=147.5mm
                                     MATERIAL:
                                        N-BK7
"""


def test_bare_dims_drop_inch_twins():
    # 3.04 is the inch value of R77.3, 0.12 of 3.1, 1.18 of 30.0, 0.06 of 1.6
    assert sorted(T._bare_dims(T.drawing_area(OLD_PCX))) == [1.6, 3.1, 30.0]


def test_bare_dims_keep_unrelated_numbers():
    txt = "   2.00\n   3.10\n"  # 2.00 in would be 50.8 mm, not 3.10
    assert T._bare_dims(txt) == [2.0, 3.1]


def test_old_dual_dimension_drawing_is_unambiguous():
    spec, _, checks = T.parse_lens(item("N-BK7 Plano-Convex Lens, Ø30.0 mm, f = 150 mm"), OLD_PCX)
    assert spec.surfaces[0].radius_mm == 77.3
    assert spec.surfaces[0].thickness_mm == 3.1
    assert checks["prescription"]["passed"]


# Newer drawing where pdftotext puts the centre-thickness label beside the NOTES header.
NEW_PCX = """\
                     3.0mm
                    0.12in                 1.0mm
                                           0.04in
                             R3.1mm
                              0.12in
NOTES/SPECIFICATIONS:                      1.5mm
                                           0.06in
1.   DESIGN WAVELENGTH: 587.6nm
2.   FOCAL LENGTH: f=6.0mm 1%
3.   BACK FOCAL LENGTH (REF): bf=5.01mm
8.   THICKNESS TOLERANCE: 0.03mm                     Ø3mm f=6mm N-BK7
                                                         N-BK7
"""


def test_paired_dims_beside_notes():
    lengths, radii = T._paired_dims(NEW_PCX)
    assert 1.5 in lengths and 1.0 in lengths and 3.0 in lengths
    assert radii == [3.1]
    assert 6.0 not in lengths  # title-block text has no inch twin


def test_thickness_label_beside_notes_is_used():
    spec, _, checks = T.parse_lens(item("N-BK7 Plano-Convex Lens, Ø3.0 mm, f = 6 mm"), NEW_PCX)
    assert spec.surfaces[0].thickness_mm == 1.5
    assert checks["prescription"]["bfl_traced_mm"] == pytest.approx(5.01, abs=0.05)


def test_rounded_radius_outside_tolerance_still_rejected():
    # R2.1 / (n-1) = 4.06 mm vs stated 4.0 mm (> 1.5 %): must stay skipped, not be forced.
    txt = NEW_PCX.replace("R3.1mm", "R2.1mm").replace("0.12in\nNOTES", "0.08in\nNOTES") \
        .replace("f=6.0mm", "f=4.0mm").replace("bf=5.01mm", "bf=3.34mm")
    with pytest.raises(ValueError, match="no prescription candidate"):
        T.parse_lens(item("N-BK7 Plano-Convex Lens, Ø3.0 mm, f = 4 mm"), txt)


def test_short_glass_name_bk7():
    assert T.find_materials("MATERIAL:\n      BK7\n") == ["N-BK7"]
    assert T.find_materials("DWG E01 REV A12\n") == []


def test_air_spaced_doublet_is_unsupported():
    it = item("Si-Ge Air-Spaced Achromatic Doublet, AR Coating: 3-5 µm, f=50 mm",
              ("MWIR Achromatic Doublets Optimized for 3 - 5 µm", "Air-Spaced Doublets"))
    with pytest.raises(ValueError, match="unsupported lens type"):
        T.parse_lens(it, "FOCAL LENGTH: 50mm 1.0% AT 4μm\nGERMANIUM\nSILICON\n")


def test_rs_rp_avg_band():
    b = T.parse_coating_bands("COATING (S1): BROADBAND HR, DIELECTRIC\n"
                              "     Rs avg. and Rp avg. >99% FROM 750-1100 nm\n")
    assert [(x.min_nm, x.max_nm, x.spec) for x in b] == [(750, 1100, "RSAVG&RPAVG>99%")]


MIRROR = """\
                                         6.8mm REF
                                         0.27in
                  25.4mm                 6.0mm
                 1.00in                  0.24in
                                       R100.0mm
                                        3.94in
NOTES/SPECIFICATIONS:
6.   THICKNESS TOLERANCE: 0.2 mm
7.   DIAMETER TOLERANCE: + 0.0/-0.2 mm
8.   COATING (S1): BROADBAND HR, DIELECTRIC          25.4 mm, f= 50.0 mm BROADBAND MIRROR,
     Rs avg. and Rp avg. >99% FROM 750-1100 nm
     AOI: 0 TO 45                                    N-BK7
"""


def test_mirror_dimensions_from_figure_only():
    spec, coating, checks = T.parse_mirror(
        item("Ø1\" Dielectric-Coated Concave Mirror, 750 - 1100 nm, f = 50 mm"), MIRROR)
    assert spec.diameter_mm == 25.4      # not the 50.0 mm focal length from the title block
    assert spec.thickness_mm == 6.0      # not the 0.2 mm tolerance from the notes
    assert spec.roc_mm == 100.0
    assert coating.text == "BROADBAND HR, DIELECTRIC"
    assert coating.aoi_deg == (0.0, 45.0)
    assert checks["roc_vs_title_f"]["passed"]


def test_focal_length_unit_typo():
    # Some drawings print "f=35.1m"; the value is still verified by the ray trace.
    txt = NEW_PCX.replace("f=6.0mm 1%", "f=6.0m ± 1%")
    spec, _, _ = T.parse_lens(item("N-BK7 Plano-Convex Lens, Ø3.0 mm, f = 6 mm"), txt)
    assert spec.efl_mm == 6.0
