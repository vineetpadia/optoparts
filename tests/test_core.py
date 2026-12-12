from datetime import datetime, timezone

import pytest

from optoparts import materials
from optoparts.importers import thorlabs as T
from optoparts.optics import simulate
from optoparts.schema import Offer

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def lens(surfaces, d=25.4, pid="L"):
    return {"id": pid, "category": "lens", "lens": {"diameter_mm": d, "surfaces": surfaces}}


PCX = lens([{"radius_mm": 25.8, "thickness_mm": 5.3, "material": "N-BK7"},
            {"radius_mm": None, "thickness_mm": 0, "material": "AIR"}])


# ---------------------------------------------------------------- materials

@pytest.mark.parametrize("name,wl,ref", [
    ("N-BK7", 587.6, 1.51680), ("N-SF10", 587.6, 1.72828), ("UVFS", 587.6, 1.45846),
    ("CaF2", 587.6, 1.43385), ("Ge", 10000, 4.004),
])
def test_index(name, wl, ref):
    assert materials.n(name, wl) == pytest.approx(ref, abs=2e-4)


def test_out_of_range():
    with pytest.raises(ValueError):
        materials.n("N-BK7", 5000)


# ---------------------------------------------------------------- optics

def test_plano_convex_matches_thick_lens_formula():
    n = materials.n("N-BK7", 587.6)
    f = 25.8 / (n - 1)
    bfl = f - 5.3 / n
    r = simulate([{"part": PCX}], 587.6, {"type": "collimated", "beam_diameter_mm": 1})
    assert r["efl_mm"] == pytest.approx(f, rel=1e-5)
    assert r["paraxial_image_distance_mm"] == pytest.approx(bfl, rel=1e-5)


def test_flipping_does_not_change_efl_but_worsens_spherical():
    src = {"type": "collimated", "beam_diameter_mm": 20}
    a = simulate([{"part": PCX}], 587.6, src, focus="best")
    b = simulate([{"part": PCX, "flipped": True}], 587.6, src, focus="best")
    assert a["efl_mm"] == pytest.approx(b["efl_mm"], rel=1e-6)
    assert b["spot_rms_radius_um"] > 2 * a["spot_rms_radius_um"]


def test_concave_mirror_focal_length_and_direction():
    m = {"id": "M", "category": "mirror", "mirror": {"shape": "concave", "diameter_mm": 25.4, "roc_mm": 200}}
    r = simulate([{"part": m}], 633, {"type": "collimated", "beam_diameter_mm": 2})
    assert r["efl_mm"] == pytest.approx(100, rel=1e-6)
    assert r["output_direction"] == "-z"


def test_keplerian_telescope_is_afocal():
    n = materials.n("N-BK7", 587.6)
    f = 25.8 / (n - 1)
    bfl = f - 5.3 / n
    r = simulate([{"part": PCX}, {"part": PCX, "flipped": True, "gap_before_mm": 2 * bfl}],
                 587.6, {"type": "collimated", "beam_diameter_mm": 4})
    assert r["afocal"] is True
    assert r["beam_magnification"] == pytest.approx(-1, rel=1e-3)


def test_vignetting_reported():
    r = simulate([{"part": PCX}], 587.6, {"type": "collimated", "beam_diameter_mm": 40})
    assert r["rays_vignetted"] > 0


# ---------------------------------------------------------------- schema: quote-only rejected

def test_offer_rejects_quote_only():
    with pytest.raises(ValueError):
        Offer(vendor="x", sku="a", url="u", currency="USD", unit_price=10, buyable=False, retrieved_at=NOW)
    with pytest.raises(ValueError):
        Offer(vendor="x", sku="a", url="u", currency="USD", unit_price=0, buyable=True, retrieved_at=NOW)


# ---------------------------------------------------------------- drawing parsing

ACHROMAT_TXT = """
                 MATERIAL
     1           N-BAF10
     2            N-SF10
                             25.4mm                        R33.3mm               R291.1mm
                                                                                 R22.3mm
                                                                              2.5mm
                                                          9.0mm
                                                           11.5mm
NOTES/SPECIFICATIONS:
1.       DESIGN WAVELENGTH: 486.1nm, 587.6nm, & 656.3nm
2.       FOCAL LENGTH: 50.2mm \u00b11%
3.       BACK FOCAL LENGTH (REF): 43.4mm
"""


def test_achromat_solved_uniquely_by_physics():
    item = {"descriptionsWithFallbacksTL": [
        {"reviewType": "Title", "content": "f = 50 mm, \u00d81\" Achromatic Doublet, ARC: 400 - 700 nm"}]}
    spec, coating, checks = T.parse_lens(item, ACHROMAT_TXT)
    assert [s.radius_mm for s in spec.surfaces] == [33.3, -22.3, -291.1]
    assert [s.thickness_mm for s in spec.surfaces[:2]] == [9.0, 2.5]
    assert [s.material for s in spec.surfaces] == ["N-BAF10", "N-SF10", "AIR"]
    assert checks["prescription"]["passed"]
    assert coating.bands[0].min_nm == 400 and coating.bands[0].max_nm == 700


def test_garbled_font_decoding():
    garbled = "".join(chr(ord(c) - 29) if c not in "\n " else c for c in "FOCAL LENGTH THORLABS")
    assert T.fix_encoding(garbled) == "FOCAL LENGTH THORLABS"


def test_mirror_bands():
    txt = ("COATING: PROTECTED SILVER\n Ravg: >97% FROM 450nm - 2\u00b5m\n Ravg: >95% FROM 2\u00b5m - 20\u00b5m\n"
           "HR 2-20 \u03bcm, Ravg: >98%, Rabs: >95%")
    b = T.parse_coating_bands(txt)
    assert (b[0].min_nm, b[0].max_nm, b[0].spec) == (450, 2000, "RAVG>97%")
    assert (b[1].min_nm, b[1].max_nm) == (2000, 20000)
    assert (b[2].min_nm, b[2].max_nm, b[2].spec) == (2000, 20000, "RAVG>98%")


@pytest.mark.parametrize("title,d", [("\u00d81\" Mirror", 25.4), ("\u00d81/2\" Lens", 12.7),
                                     ("\u00d82\" x", 50.8), ("\u00d86 mm Lens", 6.0)])
def test_diameter_from_title(title, d):
    assert T.diameter_from_title(title) == d


def test_mirror_diameter_comes_from_title_not_largest_number():
    item = {"descriptionsWithFallbacksTL": [
        {"reviewType": "Title", "content": "\u00d81\" Silver-Coated Concave Mirror, f = 50.0 mm"}]}
    txt = ("   6.8mm REF\n   6.0mm\n      R100.0mm\n   25.4mm\nNOTES/SPECIFICATIONS:\n"
           "COATING: PROTECTED SILVER\n Ravg: >97% FROM 450nm - 2\u00b5m\n f= 50.0mm\n")
    spec, coating, checks = T.parse_mirror(item, txt)
    assert spec.diameter_mm == 25.4 and spec.roc_mm == 100.0 and spec.thickness_mm == 6.0
