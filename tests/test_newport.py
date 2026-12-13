"""Newport importer tests: synthetic OCC-style product JSON (written for these tests, not copied
from the vendor) and synthetic ZMX files. Network-free: http.fetch is monkeypatched."""
import io
import zipfile

import pytest

from optoparts import http, materials
from optoparts.importers import newport as N
from optoparts.importers.base import Skip
from optoparts.importers.thorlabs import _efl_bfl
from optoparts.schema import Surface

WL = 589.0


def product(code, cls, feats, *, price=50.0, ptype="BUY", purchasable=True, obsolete=False,
            resources=(), summary=None, stock="In Stock", family="Synthetic Family"):
    return {
        "code": code, "summary": summary or f"Synthetic {code}", "purchasable": purchasable,
        "price": {"currencyIso": "USD", "priceType": ptype, "value": price},
        "stockAvailability": stock, "showPrice": True, "showCart": True, "showQuote": False, "isObsolete": obsolete,
        "baseProductName": family, "resources": list(resources),
        "classifications": [{"code": cls, "features": [
            {"code": f"npClassification/1.0/{cls}.{k}", "featureValues": [{"value": v}]}
            for k, v in feats.items()]}],
    }


def pcx_feats(R=50.0, tc=5.0, glass="N-BK7", d=25.4, efl=None, bfl=None):
    n = materials.n(glass, WL)
    f = R / (n - 1)
    efl = round(f, 2) if efl is None else efl
    bfl = round(f - tc / n, 2) if bfl is None else bfl
    return {"lensshape": "Plano-Convex", "diameter": f"{d} mm", "lensmaterial": glass,
            "antireflectioncoating": "Uncoated", "effectivefocallength": f"{efl} mm",
            "focallengthback": f"{bfl} mm", "radiusofcurvature": f"{R:.3f} mm",
            "centerthickness": f"{tc} mm",
            "edgethickness": f"{tc - (R - (R * R - d * d / 4) ** 0.5):.2f} mm", "designwavelength": "589 nm",
            "clearaperture": "&ge;central 90% of diameter"}


ZMX_TEMPLATE = """UNIT MM X W X CM MR CPMM
WAVM 1 5.461E-1 1
PWAV 1
SURF 0
  DISZ INFINITY
{body}SURF 9
  DISZ 0
"""


def zmx_zip(surfs):
    body = ""
    for i, (R, t, g) in enumerate(surfs, 1):
        body += f"SURF {i}\n  CURV {0.0 if R is None else 1 / R!r} 0 0\n  DISZ {t}\n"
        if g != "AIR":
            body += f"  GLAS {g} 0 0\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SYN.ZMX", ZMX_TEMPLATE.format(body=body).encode("utf-16"))
    return buf.getvalue()


ZMX_URL = "/medias/sys_master/synthetic/SYN-ZEMAX.zip"
ZMX_RES = {"code": "Software", "fileType": "ZIP", "pdfUrl": ZMX_URL, "requiresLogin": False,
           "resourceType": "Software", "title": "SYN_ZEMAX"}


@pytest.fixture
def fake_fetch(monkeypatch):
    files: dict[str, bytes] = {}

    def fetch(url, *a, **k):
        if url not in files:
            raise AssertionError(f"unexpected network access: {url}")
        return files[url]
    monkeypatch.setattr(http, "fetch", fetch)
    return files


# ---------------------------------------------------------------- discovery / politeness

def test_crawl_delay_applied_to_all_hosts():
    for h in ("www.newport.com", "api.p1.mks.com"):
        assert http.HOST_DELAYS[h] >= 10


def test_parse_sitemap_and_candidates():
    xml = ("<urlset>" + "".join(f"<url><loc>https://www.newport.com/{p}</loc></url>" for p in
           ["f/some-family", "p/KPX094", "p/KPX094AR.14", "p/PAC040", "p/10D20ER.2", "p/05D20ER.2-PK",
            "p/10DC500ER.2", "p/10E20ER.2", "p/M-460A", "p/KPA10", "p/CKX006"]) + "</urlset>")
    skus = N.parse_sitemap(xml)
    assert "some-family" not in skus and len(skus) == 10
    c = N.candidates(skus)
    assert c[:3] == ["KPX094", "KPX094AR.14", "PAC040"]
    assert "10E20ER.2" not in c and "M-460A" not in c and "KPA10" not in c and "CKX006" not in c
    assert c.index("10D20ER.2") < c.index("10DC500ER.2")
    assert N.candidates(skus, kinds=("lens",), prefixes=["PAC"]) == ["PAC040"]


def test_pack_skipped_without_network(fake_fetch):
    with pytest.raises(Skip, match="pack"):
        N._thunk("05D20ER.2-PK", True)()


# ---------------------------------------------------------------- attribute parsing

def test_attribute_helpers():
    assert N.length_mm("51.680 mm") == 51.68
    assert N.length_mm("-6.861 mm") == -6.861
    assert N.length_mm("10.622") == 10.622
    assert N.length_mm("Plano") is None
    with pytest.raises(Skip):
        N.length_mm("2 in")
    assert N.wavelength_nm("589 nm") == 589
    assert N.wavelength_nm("2.94 µm") == pytest.approx(2940)
    assert N.wavelength_nm("486.1, 587.6, 656.3 nm") == 587.6
    assert N.band_nm("1.1-20 µm") == (1100, 20000)
    assert N.band_nm("480-20,000 nm") == (480, 20000)
    assert N.band_nm("1064 nm") == (1064, 1064)
    assert N.clear_aperture("≥central 90% of diameter", 25.4) == pytest.approx(22.86)
    assert N.clear_aperture("11.5 mm", 12.7) == 11.5
    assert N.clean("CaF<sub>2</sub>") == "CaF2"
    assert N.clean("Borofloat&reg; 33") == "Borofloat 33"


def test_parse_reflectivity_ignores_back_side_ar():
    b = N.parse_reflectivity("Ravg>96%, Rmin>93% @ 480-1100 nm; Ravg>98.5% @ 1.1-20 µm")
    assert [(x.min_nm, x.max_nm) for x in b] == [(480, 1100), (1100, 20000)]
    assert b[0].spec == "Ravg>96%,Rmin>93%"
    b = N.parse_reflectivity("UF.20: Rs, Rp>99% @ 710–890 nm; AR.14: Ts, Tp>99% @ 430–700 nm")
    assert len(b) == 1 and b[0].min_nm == 710 and b[0].spec == "Rs,Rp>99%"
    assert N.parse_reflectivity("Rs>99.7%, Rp>99% @ 1064 nm")[0].min_nm == 1064


# ---------------------------------------------------------------- offers

def test_offer_requires_buy_price():
    p = product("KPX1", "Spherical_Lenses_Classification", pcx_feats())
    o = N.make_offer(p)
    assert o.unit_price == 50 and o.url == "https://www.newport.com/p/KPX1" and o.in_stock is True
    for kw in ({"ptype": "FROM"}, {"purchasable": False}, {"price": 0}):
        with pytest.raises(Skip, match="purchasable"):
            N.make_offer(product("KPX1", "Spherical_Lenses_Classification", pcx_feats(), **kw))
    for flags in ({"showCart": False}, {"showCart": None}, {"showQuote": True}, {"suppress": True}):
        with pytest.raises(Skip, match="purchasable"):
            N.make_offer({**p, **flags})
    with pytest.raises(Skip, match="obsolete"):
        N.make_offer(product("KPX1", "Spherical_Lenses_Classification", pcx_feats(), obsolete=True))
    assert N.stock_flag({"stockAvailability": "4 Weeks"}) is False
    assert N.stock_flag({"stockAvailability": "Contact Us"}) is None


# ---------------------------------------------------------------- lenses

def test_plano_convex_verified_from_listing(fake_fetch):
    part = N.import_product(product("KPX1", "Spherical_Lenses_Classification", pcx_feats()))
    L = part.lens
    assert part.id == "newport:KPX1" and L.lens_type == "plano-convex"
    assert [s.radius_mm for s in L.surfaces] == [50.0, None]
    assert L.materials == ["N-BK7"] and L.clear_aperture_mm == pytest.approx(22.86)
    chk = part.checks["prescription"]
    assert chk["passed"] and chk["source"] == "listing-attributes" and chk["efl_err_pct"] < 0.05
    assert part.checks["edge_thickness"]["diff_mm"] < 0.05
    assert part.coating.kind == "uncoated"


def test_wrong_stated_efl_is_refused(fake_fetch):
    f = pcx_feats()
    f["effectivefocallength"] = f"{float(f['effectivefocallength'].split()[0]) * 1.03:.2f} mm"
    with pytest.raises(Skip, match="EFL/BFL"):
        N.import_product(product("KPX1", "Spherical_Lenses_Classification", f))


def test_wrong_stated_bfl_is_refused(fake_fetch):
    f = pcx_feats()
    f["focallengthback"] = f"{float(f['focallengthback'].split()[0]) + 4.0:.2f} mm"  # > 3 %
    with pytest.raises(Skip, match="EFL/BFL"):
        N.import_product(product("KPX1", "Spherical_Lenses_Classification", f))


def test_missing_bfl_is_skipped(fake_fetch):
    f = pcx_feats()
    del f["focallengthback"]
    with pytest.raises(Skip, match="BFL"):
        N.import_product(product("CAPX1", "Spherical_Lenses_Classification", f))


def test_negative_lens_signs(fake_fetch):
    n = materials.n("FUSED_SILICA", WL)
    R, tc = 23.0, 2.5
    f = -R / (n - 1)
    feats = {"lensshape": "Plano-Concave", "diameter": "25.4 mm", "lensmaterial": "UV Fused Silica",
             "antireflectioncoating": "430-700 nm", "coatingtype": "Visible Multilayer",
             "effectivefocallength": f"{-f:.2f} mm",  # sign omitted on purpose
             "focallengthback": f"{f - tc / n:.2f} mm", "radiusofcurvature": f"-{R} mm",
             "centerthickness": f"{tc} mm", "designwavelength": "589 nm"}
    part = N.import_product(product("SPC1", "Spherical_Lenses_Classification", feats))
    assert part.lens.efl_mm < 0 and part.lens.surfaces[0].radius_mm == -R
    assert part.lens.materials == ["FUSED_SILICA"]
    assert part.coating.kind == "broadband-AR" and part.coating.bands[0].min_nm == 430


def test_unsupported_lens_types(fake_fetch):
    f = pcx_feats()
    f["lensshape"] = "Plano-Convex Cylindrical"
    with pytest.raises(Skip, match="unsupported lens type"):
        N.import_product(product("CKX1", "Spherical_Lenses_Classification", f))
    with pytest.raises(Skip, match="unsupported lens type"):
        N.import_product(product("KPA1", "Aspheric_Lenses_Classification", pcx_feats()))
    # not a lens or mirror at all -> out of scope
    assert N.import_product(product("X1", "Waveplates_Classification", {})) is None


DOUBLET_SURFS = [Surface(radius_mm=34.6, thickness_mm=7.8, material="N-BAF10"),
                 Surface(radius_mm=-21.5, thickness_mm=2.0, material="N-SF10"),
                 Surface(radius_mm=-233.0, thickness_mm=0, material="AIR")]


def doublet_feats(with_thicknesses=True):
    e, b = _efl_bfl(DOUBLET_SURFS, WL, 25.4)
    f = {"lenstype": "Achromatic Doublet", "diameter": "25.4 mm", "lensmaterial": "N-BAF10/N-SF10",
         "antireflectioncoating": "400-700 nm", "effectivefocallength": f"{e:.1f} mm",
         "focallengthback": f"{b:.1f} mm", "radiusofcurvature": "34.600 mm", "radius2": "-21.500 mm",
         "radius3": "-233.000 mm", "centerthickness": "9.8 mm", "designwavelengths": "589 nm"}
    if with_thicknesses:
        f |= {"thicknesscenter1": "7.8 mm", "thicknesscenter2": "2.0 mm"}
    return f


def test_doublet_with_agreeing_zmx(fake_fetch):
    # legacy glass names in the ZMX (BAFN10, SF10) are matched by refractive index
    fake_fetch["https://www.newport.com" + ZMX_URL] = zmx_zip(
        [(34.6, 7.8, "BAFN10"), (-21.5, 2.0, "SF10"), (-233.0, 0, "AIR")])
    part = N.import_product(product("PAC1", "Achromatic_Lenses_Classification", doublet_feats(),
                                    resources=[ZMX_RES]))
    assert part.lens.lens_type == "achromatic-doublet"
    assert part.lens.materials == ["N-BAF10", "N-SF10"]
    assert part.checks["zmx_crosscheck"]["agrees"] is True
    assert part.checks["prescription"]["source"] == "listing-attributes"
    assert any(s.kind == "zemax" for s in part.sources)


def test_zmx_primary_when_listing_lacks_thicknesses(fake_fetch):
    fake_fetch["https://www.newport.com" + ZMX_URL] = zmx_zip(
        [(34.6, 7.8, "N-BAF10"), (-21.5, 2.0, "N-SF10"), (-233.0, 0, "AIR")])
    part = N.import_product(product("PAC2", "Achromatic_Lenses_Classification",
                                    doublet_feats(with_thicknesses=False), resources=[ZMX_RES]))
    assert part.checks["prescription"]["source"] == "zmx"
    assert part.checks["zmx_primary"]["listing_reason"] == "listing lacks doublet element thicknesses"
    assert [s.thickness_mm for s in part.lens.surfaces] == [7.8, 2.0, 0.0]


def test_zmx_glass_must_match_listing(fake_fetch):
    fake_fetch["https://www.newport.com" + ZMX_URL] = zmx_zip(
        [(34.6, 7.8, "N-BK7"), (-21.5, 2.0, "N-SF10"), (-233.0, 0, "AIR")])
    with pytest.raises(Skip):
        N.import_product(product("PAC3", "Achromatic_Lenses_Classification",
                                 doublet_feats(with_thicknesses=False), resources=[ZMX_RES]))


def test_disagreeing_sources_that_both_verify_are_ambiguous(fake_fetch):
    # ZMX with a slightly different (but still EFL/BFL-consistent) thickness
    f = pcx_feats(R=50.0, tc=5.0)
    fake_fetch["https://www.newport.com" + ZMX_URL] = zmx_zip([(50.0, 5.2, "N-BK7"), (None, 0, "AIR")])
    with pytest.raises(Skip, match="ambiguous"):
        N.import_product(product("KPX2", "Spherical_Lenses_Classification", f, resources=[ZMX_RES]))


def test_disagreeing_zmx_that_fails_is_recorded(fake_fetch):
    fake_fetch["https://www.newport.com" + ZMX_URL] = zmx_zip([(60.0, 5.0, "N-BK7"), (None, 0, "AIR")])
    part = N.import_product(product("KPX3", "Spherical_Lenses_Classification", pcx_feats(),
                                    resources=[ZMX_RES]))
    assert part.checks["zmx_crosscheck"]["agrees"] is False
    assert part.checks["zmx_crosscheck"]["zmx_trace_passed"] is False


def test_zmx_requiring_login_is_ignored(fake_fetch):
    res = dict(ZMX_RES, requiresLogin=True)
    part = N.import_product(product("KPX4", "Spherical_Lenses_Classification", pcx_feats(), resources=[res]))
    assert "zmx_crosscheck" not in part.checks


# ---------------------------------------------------------------- mirrors

def mirror_feats(**kw):
    f = {"mirrorshape": "Round", "diameter": "25.4 mm", "mirrorsize": "Ø25.4 mm", "thickness": "6.0 mm",
         "material": "Borofloat® 33", "coatingtype": "Protected Silver", "coatingcode": "ER.2",
         "angleofincidence": "0-45°", "surfaceflatness": "&lambda;/10 at 632.8 nm",
         "clearaperture": "&ge;central 80% of diameter",
         "reflectivity": "R<sub>avg</sub>>96% @ 480-1100 nm;R<sub>avg</sub>>98.5% @ 1.1-20 &micro;m"}
    f.update(kw)
    return {k: v for k, v in f.items() if v is not None}


def test_flat_mirror():
    part = N.import_product(product("10D1", "Broadband_Metallic_Mirrors_Classification", mirror_feats()))
    M = part.mirror
    assert part.category == "mirror" and M.shape == "flat" and M.diameter_mm == 25.4
    assert M.thickness_mm == 6.0 and M.surface_accuracy == "λ/10" and M.substrate == "Borofloat 33"
    assert M.clear_aperture_mm == pytest.approx(20.32)
    assert part.coating.kind == "protected-silver" and part.coating.aoi_deg == (0, 45)
    assert [(b.min_nm, b.max_nm) for b in part.coating.bands] == [(480, 1100), (1100, 20000)]


def test_concave_mirror_roc_vs_focal_length():
    f = mirror_feats(mirrorshape="Concave", radiusofcurvature="-500 mm", effectivefocallength="250 mm",
                     thickness=None, edgethickness="6.35 mm", mirrorsize=None)
    part = N.import_product(product("10DC1", "Concave_Mirrors_Classification", f))
    assert part.mirror.roc_mm == 500 and part.mirror.efl_mm == 250
    assert part.checks["roc_vs_stated_f"]["passed"]
    f["effectivefocallength"] = "200 mm"
    with pytest.raises(Skip, match="ROC inconsistent"):
        N.import_product(product("10DC2", "Concave_Mirrors_Classification", f))


def test_non_round_mirror_skipped():
    with pytest.raises(Skip, match="unsupported mirror shape"):
        N.import_product(product("10E1", "Broadband_Metallic_Mirrors_Classification",
                                 mirror_feats(mirrorshape="Elliptical")))


def test_pack_title_skipped():
    with pytest.raises(Skip, match="pack"):
        N.import_product(product("05D1", "Broadband_Metallic_Mirrors_Classification", mirror_feats(),
                                 summary="Silver Mirror Pack, Borofloat, 12.7 mm, Qty 10"))


def test_square_mirror_is_rectangular_outline():
    f = mirror_feats(mirrorshape="Square", diameter=None, mirrorsize="25.4 x 25.4 mm",
                     clearaperture=">90% of Side Length")
    part = N.import_product(product("10SJ1", "Broadband_Metallic_Mirrors_Classification", f))
    M = part.mirror
    assert M.shape == "flat" and M.outline == "rectangular" and M.width_mm == M.height_mm == 25.4
    assert M.diameter_mm == pytest.approx(25.4 * 2 ** 0.5, abs=1e-3)
    with pytest.raises(Skip, match="width x height"):
        N.import_product(product("10SJ2", "Broadband_Metallic_Mirrors_Classification",
                                 mirror_feats(mirrorshape="Square", diameter=None, mirrorsize=None)))
