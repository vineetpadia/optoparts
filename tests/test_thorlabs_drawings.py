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


# ---------------------------------------------------------------- 2026-12 parser fixes

# Old LE/LF-style drawing: no diameter in the storefront title, Ø rendered as ® in the title
# block, inch value above mm value (".323" over "8.2", ".197" over an integer "5"), BFL printed
# as "BACK FOCAL:", and the centre thickness placed beside the notes.
OLD_MENISCUS = """\
                                                       .462
                                                       11.7
       A     2.000
                              .094
                               2.4
                                 50.8
                                                       1.543
                                                       R39.2

                                                       3.657
                                                       R92.9
             FOCAL LENGTH: 125.0mm                                .323
             BACK FOCAL: 116.1mm                                   8.2
             DESIGN WAVELENGTH:  633nm
             DIAMETER TOLERANCE: +0.00mm/-0.10mm
                                       TITLE:
                                          ®50.8mm BK7 POSITIVE MINUISCUS LENS
                                       MATERIAL:
                                          BK7, Grade A
"""


def test_diameter_from_title_block_confirmed_by_figure():
    assert T.diameter_from_drawing(OLD_MENISCUS) == 50.8
    # a title-block value that is not also a figure dimension is not trusted
    assert T.diameter_from_drawing(OLD_MENISCUS.replace("®50.8mm", "®25.4mm")) is None
    assert T.diameter_from_title("BK7 Bi-Convex Lens, DIA = 6.0 mm, f = 15.00 mm") == 6.0


def test_bare_pairs_inch_over_mm_anywhere():
    lengths, radii = T._bare_pairs(OLD_MENISCUS)
    assert 8.2 in lengths and 11.7 in lengths and 2.4 in lengths
    assert radii == [39.2, 92.9]
    txt = "   .197\n   bla\n    5\n  7.874\n  R200\n   1\"\n   25.4\n"
    lengths, radii = T._bare_pairs(txt)
    assert 5.0 in lengths and 25.4 in lengths and radii == [200.0]


def test_old_meniscus_without_title_diameter():
    spec, _, checks = T.parse_lens(item("BK7 Positive Meniscus Lens"), OLD_MENISCUS)
    assert spec.diameter_mm == 50.8
    assert spec.bfl_mm == 116.1
    assert [(s.radius_mm, s.thickness_mm) for s in spec.surfaces] == [(39.2, 8.2), (92.9, 0)]
    assert checks["prescription"]["edge_thickness_dims_matched"] == 1


def test_ref_dims():
    assert T._ref_dims("   1.7mm\n   0.07in\n     REF\n   3.1mm\n") == {1.7}
    assert T._ref_dims("  6.8mm REF\n") == {6.8}
    assert T._ref_dims("  0.06\n  1.6\n (REF)\n") == {1.6}
    # "(REF)" far to the right of an unrelated label on the same line belongs elsewhere
    assert 3.5 not in T._ref_dims("      13.0mm\n      0.51in\n3.5mm       (REF)\n")


# Plano-concave whose radius label lost its "R" (radius fixes EFL; thickness must give the BFL).
PCC_NO_R = """\
                                         7.3mm
                                         0.29in
                                          (REF)
        25.4mm             A
       1.00in
                              3.5mm
                              0.14in
                                         23.4mm
                                          0.92in
NOTES/SPECIFICATIONS:
1.   DESIGN WAVELENGTH: 587.6nm
2.   FOCAL LENGTH: f=- 29.8mm
3.   BACK FOCAL LENGTH(REF): bf=-31.7mm
                                     MATERIAL
                                     N-SF11
"""


def test_unprefixed_radius_plano_concave():
    spec, _, checks = T.parse_lens(item("N-SF11 Plano-Concave Lens, f = -29.8 mm, Ø1\""), PCC_NO_R)
    assert spec.efl_mm == -29.8   # "f=- 29.8mm"
    assert [(s.radius_mm, s.thickness_mm) for s in spec.surfaces] == [(-23.4, 3.5), (None, 0)]
    assert checks["prescription"]["radius_from_unprefixed_dimension"]
    # a wrong unlabelled length cannot pass: the EFL check rejects it
    with pytest.raises(ValueError, match="no prescription candidate"):
        T.parse_lens(item("N-SF11 Plano-Concave Lens, f = -29.8 mm, Ø1\""), PCC_NO_R.replace("23.4mm", "21.0mm"))


def test_focal_length_double_decimal_typo():
    txt = PCC_NO_R.replace("f=- 29.8mm", "f=-29.8.0mm")
    spec, _, _ = T.parse_lens(item("N-SF11 Plano-Concave Lens, f = -29.8 mm, Ø1\""), txt)
    assert spec.efl_mm == -29.8


def test_glass_equivalents_and_numbered_table():
    txt = "            MATERIAL\nI              E-BAF11\n2              N-SF11\n"
    assert T.numbered_materials(txt) == ["BAF11", "N-SF11"]
    assert T.find_materials("BAFN10-     SFL6\n") == ["N-BAF10", "SFL6"]


def test_doublet_edge_hits_count_group_edge_and_centre():
    D = 25.4
    right = [T.Surface(radius_mm=91.6, thickness_mm=5.7, material="N-BK7"),
             T.Surface(radius_mm=-66.7, thickness_mm=2.2, material="SF5"),
             T.Surface(radius_mm=-197.7, thickness_mm=0, material="AIR")]
    # overall edge thickness 6.6 printed on the drawing
    assert T._edge_hits(right, [2.2, 5.7, 6.6], D) == 1
    # overall centre thickness (5.7 + 2.2 = 7.9) printed on the drawing
    assert T._edge_hits(right, [2.2, 5.7, 7.9], D) == 1
    # dimensions used as centre thicknesses are never counted as edges
    assert T._edge_hits(right, [2.2, 5.7], D) == 0


DOUBLET_EQUAL_T = """\
                  MATERIAL
     1             N-BK7
     2             N-SF8
              25.4mm
             1.00in
                                         R55.3mm
                                          2.18in
                    R44.5mm
                     1.75in
                                         R930.5mm
                                          36.63in
                                     6.0mm
                                     0.24in
                          6.0mm
                          0.24in
NOTES/SPECIFICATIONS:                   12.0mm
                                         0.47in
1.       DESIGN WAVELENGTH: 706.5nm, 855.0nm, & 1015.0nm
2.       FOCAL LENGTH: 125.0mm 1% AT 855.8nm
3.       BACK FOCAL LENGTH (REF): 115.42mm
"""


def test_doublet_with_equal_element_thicknesses():
    spec, _, checks = T.parse_lens(item("Ø1\" Achromatic Doublet, f = 125 mm", ("Achromatic Doublets",)),
                                   DOUBLET_EQUAL_T)
    assert [s.thickness_mm for s in spec.surfaces] == [6.0, 6.0, 0]
    assert spec.materials == ["N-BK7", "N-SF8"]
    assert checks["prescription"]["passed"]


RECT = """\
                          36.0mm
                           1.42in
                                                           25.0mm
                                                            0.98in
                                                                      1.0mm
                                                                      0.04in
NOTES/SPECIFICATIONS:
1.    CLEAR APERTURE: >22.5x32.4mm
2.    SURFACE FLATNESS: λ AT 632.8nm OVER CLEAR APERTURE
7.    COATING: PROTECTED SILVER
            Ravg >97% FROM 450nm-2μm
            AOI: 0 TO 45
                                               UV GRADE FUSED SILICA
"""


def test_rectangular_mirror():
    it = item("25 mm x 36 mm Protected Silver Mirror", ("Protected Silver Mirrors", "Plano Metallic Mirrors"))
    spec, coating, _ = T.parse_mirror(it, RECT)
    assert (spec.outline, spec.width_mm, spec.height_mm) == ("rectangular", 25.0, 36.0)
    assert spec.diameter_mm == pytest.approx(43.83, abs=0.01)
    assert spec.thickness_mm == 1.0 and spec.clear_aperture_mm == 22.5
    assert coating.kind == "protected-silver"
    assert T.rect_from_title('1/2" x 1/2" Protected Aluminum Mirror') == (12.7, 12.7)
    with pytest.raises(ValueError, match="not confirmed"):
        T.parse_mirror(item("25 mm x 40 mm Protected Silver Mirror", ("Mirrors",)), RECT)


def test_concave_shape_from_breadcrumb_and_average_band():
    txt = MIRROR.replace("Rs avg. and Rp avg. >99% FROM 750-1100 nm",
                         "Rs and Rp >99% AVERAGE OVER WAVELENGTH RANGE") \
        + "7.   DESIGN WAVELENGTH RANGE: 750-1100nm\n"
    it = item("Ø1\" Herriott Cell Mirror, No Hole, f = 50 mm", ("Concave Mirrors for Herriott Cells", "Concave Mirrors"))
    spec, coating, _ = T.parse_mirror(it, txt)
    assert spec.shape == "concave" and spec.roc_mm == 100.0
    assert [(b.min_nm, b.max_nm, b.spec) for b in coating.bands] == [(750, 1100, "RS&RPAVG>99%")]
    with pytest.raises(ValueError, match="unsupported mirror geometry"):
        T.parse_mirror(item("Ø1\" Herriott Cell Mirror, Ø4 mm Center Hole, f = 50 mm", ("Concave Mirrors",)), txt)


# ---------------------------------------------------------------- Zemax cross-check

def _zmx(surfs):
    out = ["VERS 120928 0 30221", "MODE SEQ", "UNIT MM X W X CM MR CPMM", "WAVM 1 5.876E-1 1", "PWAV 1",
           "SURF 0", "  TYPE STANDARD", "  CURV 0.0", "  DISZ INFINITY"]
    for i, (r, t, g) in enumerate(surfs, 1):
        out += [f"SURF {i}", "  TYPE STANDARD", f"  CURV {0.0 if r is None else 1 / r!r} 0 0 0 0 \"\"",
                f"  DISZ {t}"] + ([f"  GLAS {g} 0 0 0 0 0 0 0 0 0 0"] if g else []) + ["  DIAM 1.27E+1 1 0 0 1 \"\""]
    out += [f"SURF {len(surfs) + 1}", "  TYPE STANDARD", "  CURV 0.0", "  DISZ 0"]
    return "\n".join(out) + "\n"


PCX_SURFS = [T.Surface(radius_mm=51.5, thickness_mm=3.6, material="N-BK7"),
             T.Surface(radius_mm=None, thickness_mm=0, material="AIR")]


def _xcheck(zsurfs, surfs=PCX_SURFS, efl=None, bfl=None, err=None):
    e, b = T._efl_bfl(PCX_SURFS, 587.6, 25.4)
    return T.zemax_crosscheck(lambda: (_zmx(zsurfs), "https://cdn/x.zmx?v=1"), surfs,
                              efl or e, bfl or b, 587.6, 25.4, err)


def test_zemax_agrees_within_rounding_and_orientation():
    rec, adopted, _ = _xcheck([(51.48, 3.6, "N-BK7"), (None, 96.0, None)])
    assert rec["status"] == "agree" and rec["zmx_orientation"] == "same" and adopted is None
    rec, adopted, _ = _xcheck([(None, 3.6, "N-BK7"), (-51.5, 96.0, None)])  # file has the lens flipped
    assert rec["status"] == "agree" and rec["zmx_orientation"] == "reversed"


def test_zemax_adopted_only_if_it_reproduces_stated_efl_bfl():
    # thickness differs beyond rounding but the ZMX still reproduces EFL/BFL -> ZMX preferred
    rec, adopted, check = _xcheck([(51.5, 3.9, "N-BK7"), (None, 96.0, None)])
    assert rec["status"] == "disagree-zmx-adopted" and adopted[0].thickness_mm == 3.9
    assert check["source"] == "zemax"
    # ZMX for a different focal length -> drawing kept
    rec, adopted, _ = _xcheck([(60.0, 3.6, "N-BK7"), (None, 96.0, None)])
    assert rec["status"] == "disagree-drawing-kept" and adopted is None


def test_zemax_resolves_ambiguous_drawing():
    rec, adopted, _ = _xcheck([(51.5, 3.6, "N-BK7"), (None, 96.0, None)], surfs=None,
                              err="ambiguous prescription: multiple geometries reproduce EFL/BFL")
    assert rec["status"] == "zmx-adopted" and adopted[0].radius_mm == 51.5


def test_zemax_unavailable_is_recorded_not_fatal():
    def missing():
        raise RuntimeError("offline mode: x not cached")
    rec, adopted, _ = T.zemax_crosscheck(missing, PCX_SURFS, 100.0, 97.0, 587.6, 25.4)
    assert rec["status"] == "unavailable" and adopted is None


def test_micrometre_design_wavelength_and_thousands_separator():
    assert T.design_wavelength("1.    DESIGN WAVELENGTH: 10.6 µm\n") == 10600
    assert T.design_wavelength("FOCAL LENGTH: 50mm 1.0% AT 4μm\n") == 4000
    txt = NEW_PCX.replace("f=6.0mm 1%", "f=1,000.0 mm 1%").replace("bf=5.01mm", "bf=999.0 mm") \
        .replace("R3.1mm", "R516.8mm").replace("  0.12in\nNOTES", "  20.35in\nNOTES")
    spec, _, _ = T.parse_lens(item("N-BK7 Plano-Convex Lens, Ø3.0 mm, f = 1000 mm"), txt)
    assert spec.efl_mm == 1000.0 and spec.bfl_mm == 999.0
    assert T.coating_from_title("Ø1\" BaF2 Plano-Convex Lens, AR-Coated: 2 - 5 µm")[0] == "broadband-AR"


def test_lens_type_title_variants():
    assert T.lens_type_from_title('Ø2" UV Fused Silica, + Meniscus Lens, f = 500.0 mm') == "positive-meniscus"
    assert T.lens_type_from_title('f = -500.0 mm, Ø2" UV Fused Silica, - Meniscus Lens') == "negative-meniscus"
    assert T.lens_type_from_title('Ø1" CaF<sub>2</sub> Neg.tive  Meniscus Lens, f = -100 mm') == "negative-meniscus"
    assert T.lens_type_from_title("N-BK7 Plano-Convex Lens, f = -5 mm") == "plano-convex"


def test_zemax_ht_glass_variant_counts_as_agreement():
    surfs = [T.Surface(radius_mm=41.7, thickness_mm=10.0, material="N-BAF10"),
             T.Surface(radius_mm=-22.7, thickness_mm=2.0, material="N-SF6"),
             T.Surface(radius_mm=-75.7, thickness_mm=0, material="AIR")]
    e, b = T._efl_bfl(surfs, 1310, 30.0)
    rec, adopted, _ = T.zemax_crosscheck(
        lambda: (_zmx([(41.69, 10.0, "N-BAF10"), (-22.7, 2.0, "N-SF6HT"), (-75.68, 40, None)]), "u"),
        surfs, e, b, 1310, 30.0)
    assert rec["status"] == "agree" and adopted is None


def test_zemax_legacy_glass_name_is_equivalent():
    surfs = [T.Surface(radius_mm=33.3, thickness_mm=9.0, material="N-BAF10"),
             T.Surface(radius_mm=-22.3, thickness_mm=2.5, material="N-SF10"),
             T.Surface(radius_mm=-291.1, thickness_mm=0, material="AIR")]
    e, b = T._efl_bfl(surfs, 587.6, 25.4)
    rec, adopted, _ = T.zemax_crosscheck(
        lambda: (_zmx([(33.34, 9.0, "N-BAF10"), (-22.28, 2.5, "SF10"), (-291.07, 40, None)]), "u"),
        surfs, e, b, 587.6, 25.4)
    assert rec["status"] == "agree" and rec["zmx_materials"] == ["N-BAF10", "SF10"] and adopted is None
    assert not T._same_glass("N-SF10", "N-SF11")
