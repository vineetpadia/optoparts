"""Lambda Research Optics importer: network-free tests with synthetic Store-API records and
synthetic catalogue text in the layout of the vendor's PDF (pdftotext -layout)."""
import pytest

from optoparts import materials
from optoparts.importers import lambda_research as L
from optoparts.importers.base import Skip

CATALOG = """
   Part No .      D ( mm ) @ 633 nm R ( mm ) tc ( mm )        Part No.   D ( mm ) @ 633 nm  R ( mm ) tc ( mm )
PCC-25.4B-100         25.4     -194.1      100            3.0          PCC-50.8B-150           50.8          -291.2       150          4.0
                                                    Part No.        ( mm ) @ 532 nm @ 633 nm ( mm ) ( mm ) ( mm )
                                       BCC-25.4B-100      25.4    -96.3 -97.07       100   2.9   4.5
   Part No   .    ( mm ) ( mm )    @ 532 nm @ 633 nm ( mm )
PCX-25.4B-050             25.4    25.75      49.57        50     5.3          PCX-50.8B-300         50.8 154.50                297.42      300       6.4
PCX-25.4B-075             25.4    38.63      74.36        75     4.0
PCX-12.7B-8000      12.7 4120.0 7931.16 8000
"""


def setup_module():
    L._CATALOG = L.parse_catalog(CATALOG)


def teardown_module():
    L._CATALOG = None


def variation(sku, variation, price_cents=4000, purchasable=True, cart="Add to cart"):
    return {"id": 1, "sku": "", "description": f"<p>{sku}</p>", "variation": variation,
            "permalink": "https://www.lambda.cc/product/x/?attribute_x=1",
            "prices": {"price": str(price_cents), "currency_code": "USD", "currency_minor_unit": 2},
            "is_purchasable": purchasable, "is_in_stock": True, "add_to_cart": {"text": cart},
            "_api_url": "https://www.lambda.cc/wp-json/wc/store/v1/products?type=variation&parent=1"}


PCX_FAM = {"title": "Plano Convex Lens – BK7A", "lens_type": "plano-convex", "roc_table": {50.0: 25.75},
           "desc": "BK7 for Visible Near IR applications Focal length designed at 633nm Clear Aperture: > 85% of diameter"}


def test_catalogue_parsing_two_column_layout():
    c = L.catalog()
    assert c["PCC-25.4B-100"][0]["tokens"] == [25.4, -194.1, 100, 3.0]
    assert c["PCC-50.8B-150"][0]["tokens"] == [50.8, -291.2, 150, 4.0]
    assert c["BCC-25.4B-100"][0]["header_wl"] == [532, 633]
    assert c["PCX-25.4B-050"][0]["tokens"] == [25.4, 25.75, 49.57, 50, 5.3]


def test_attrs_and_inch_dimensions():
    v = variation("X", "Material: BK7 Grade A, Diameter: 1.0&#8243; dia, Focal Length: 050 mm @ 633nm")
    a = L.attrs(v)
    assert a["material"] == "BK7 Grade A" and a["focal length"] == "050 mm @ 633nm"
    assert L.length_mm(a["diameter"]) == 25.4
    assert L.dimension("0.5&#8243; dia x 0.25&#8243; t".replace("&#8243;", "″")) == (12.7, 6.35)
    assert L.dimension("36.0mm dia. X 5.5mm t") == (36.0, 5.5)


def test_plano_convex_from_catalogue_radius_and_thickness():
    v = variation("PCX-25.4B-050", "Material: BK7 Grade A, Diameter: 1.0″ dia, Focal Length: 050 mm @ 633nm")
    p = L.lens_part(v, PCX_FAM)
    assert p.id == "lambda:PCX-25.4B-050" and p.offer.unit_price == 40.0 and p.offer.currency == "USD"
    s = p.lens.surfaces
    assert s[0].radius_mm == 25.75 and s[0].thickness_mm == 5.3 and s[1].radius_mm is None
    assert p.lens.efl_mm == 50 and p.lens.design_wavelength_nm == 633 and s[0].material == "N-BK7"
    ch = p.checks["prescription"]
    assert ch["passed"] and ch["radius_source"] == "catalogue" and ch["store_roc_table_agrees"]
    assert ch["tc_independently_verified"] is False and "N-BK7" in ch["material_note"]
    assert {x.kind for x in p.sources} == {"storefront-api", "catalog-pdf"}


def test_plano_concave_store_radius_catalogue_focal_length():
    fam = {"title": "Plano Concave Lens", "lens_type": "plano-concave", "roc_table": {}, "desc": "f = -R/(n-1)"}
    v = variation("PCC-25.4B-100", "Diameter: 1.0″ dia, Material: BK7 Grade A, Radius: 100 mm")
    p = L.lens_part(v, fam)
    assert p.lens.efl_mm == -194.1 and p.lens.design_wavelength_nm == 633
    assert p.lens.surfaces[0].radius_mm == -100 and p.checks["prescription"]["radius_source"] == "store"


def test_biconcave_columns_assigned_by_header_and_edge_thickness_checked():
    fam = {"title": "Bi-Concave Lens", "lens_type": "bi-concave", "roc_table": {}, "desc": ""}
    v = variation("BCC-25.4B-100", "Dimension: 1.0″ dia, Material: BK7 Grade A, Radius: 100 mm", 6000)
    p = L.lens_part(v, fam)
    ch = p.checks["prescription"]
    # f@633 is the last header column; both columns must be reproduced
    assert p.lens.efl_mm == -97.07 and p.lens.design_wavelength_nm == 633
    assert [c["wavelength_nm"] for c in ch["catalogue_focal_columns_verified"]] == [532, 633]
    assert p.lens.surfaces[0].thickness_mm == 2.9 and p.lens.edge_thickness_mm == 4.5
    assert ch["tc_independently_verified"] and "edge thickness" in ch["independent_checks"]


def test_wrong_radius_or_missing_thickness_refused():
    v = variation("PCX-25.4B-075", "Material: BK7 Grade A, Diameter: 1.0″ dia, Focal Length: 060 mm @ 633nm")
    with pytest.raises(Skip, match="store focal length"):
        L.lens_part(v, PCX_FAM)
    v = variation("PCX-12.7B-8000", "Material: BK7 Grade A, Diameter: 0.5″ dia, Focal Length: 8000 mm @ 633nm")
    with pytest.raises(Skip, match="thickness"):
        L.lens_part(v, PCX_FAM)
    v = variation("PCX-50.8B-999", "Material: BK7 Grade A, Diameter: 2.0″ dia, Focal Length: 999 mm @ 633nm")
    with pytest.raises(Skip, match="unverifiable prescription"):
        L.lens_part(v, PCX_FAM)


def test_quote_only_or_unpriced_variations_refused():
    for v in (variation("PCX-25.4B-050", "Material: BK7 Grade A, Diameter: 1.0″ dia, Focal Length: 050 mm @ 633nm", 0),
              variation("PCX-25.4B-050", "Material: BK7 Grade A, Diameter: 1.0″ dia, Focal Length: 050 mm @ 633nm",
                        purchasable=False),
              variation("PCX-25.4B-050", "Material: BK7 Grade A, Diameter: 1.0″ dia, Focal Length: 050 mm @ 633nm",
                        cart="Read more")):
        with pytest.raises(Skip, match="no online price"):
            L.lens_part(v, PCX_FAM)


def test_mirrors_bands_only_as_stated():
    bhr = {"title": "Broadband Laser Mirrors", "desc": "average reflectance of at least 99% ... Wavelength Table "
           "Wavelength Wavelength Region (nm) 280 245-330nm 800 650-1000nm Clear Aperture: >85% of diameter"}
    p = L.mirror_part(variation("BHR-2506B-800", "Dimension: 1.0″ dia x 0.25″ t, Material: BK7 Grade A, "
                                                 "Wavelength: 800 nm", 10500), bhr)
    assert p.mirror.shape == "flat" and p.mirror.diameter_mm == 25.4 and p.mirror.thickness_mm == 6.35
    assert p.coating.bands[0].min_nm == 650 and p.coating.bands[0].spec == "Ravg>99%"
    pag = {"title": "Protected Silver Mirrors", "desc": "Broadband reflectors"}
    q = L.mirror_part(variation("PAG-PM-2506B-VIS", "Substrate Type: Plane Mirror Blanks, Dimension: 1.0″ dia x "
                                                    "0.25″ t, Material: BK7 Grade A, Wavelength: VIS", 5200), pag)
    assert q.coating.kind == "protected-silver" and q.coating.bands == []     # 'VIS' not quantified
    hr = {"title": "Laser Line High Reflectors", "desc": "Note"}
    r = L.mirror_part(variation("HR-2506B-633-45P", "Dimension: 1.0″ dia x 0.25″ t, Material: BK7 Grade A, "
                                                    "Wavelength: 633nm, AOI – Polarization: 45° P-pol", 9500), hr)
    assert r.coating.bands[0].min_nm == 633 and r.coating.bands[0].spec == "HR" and r.coating.aoi_deg == (45, 45)


def test_classification():
    def cls(name, cat=""):
        return L.classify({"name": name, "categories": [{"name": cat}]})
    assert cls("Plano Convex Lens &#8211; BK7A (PCX)") == ("lens", "plano-convex")
    assert cls("Plano Convex Mirror Blanks (PCXM)")[0] == "skip"
    assert cls("Achromatic (Doublet) Lens (PDA)")[0] == "skip"
    assert cls("Laser Line Partial Reflectors", "Mirrors &gt; Partial Reflectors")[0] == "other"
    assert cls("Protected Gold Mirrors (PAU)", "Metallic Mirrors") == ("mirror", None)


def test_mgf2_birefringence_noted_and_material_available():
    assert materials.resolve("MGF2") and L.MATERIALS["UV GRADE MGF2"][1]
