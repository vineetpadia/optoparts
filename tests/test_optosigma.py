"""OptoSigma importer: network-free tests on small synthetic HTML in the store's format."""
import pytest

from optoparts.importers import optosigma as O
from optoparts.importers.base import Skip

FAMILY_URL = "https://www.optosigma.com/us_en/optics/lenses/spherical-lenses/x/n-bk7-plano-convex-lenses-uncoated.html"


def spec_rows(specs: dict) -> str:
    return "".join(f'<tr class="clearfix x"><th class="col label" scope="row">{k}</th>'
                   f'<td class="col data" data-th="{k}">\n   {v}   </td></tr>' for k, v in specs.items())


def row(sku, price, specs, cart=True, delivery="in stock"):
    form = (f'<form data-product-sku="1" action="https://www.optosigma.com/us_en/checkout/cart/add/uenc/x/product/1/" '
            f'method="post"></form>') if cart else '<button title="Add to Quote">Quote</button>'
    price_html = (f'<span id="product-price-1" data-price-amount="{price}" data-price-type="finalPrice">'
                  f'<span class="price">${price}</span></span>') if price else ""
    return (f'<tr class="grouped-item" data-delivery="{delivery}" data-price="{price or 0}" data-id="1">'
            f'<td><!-- <a href="--><!--" class="link">--></td>'
            f'<td><a href="https://www.optosigma.com/us_en/item-{sku.lower()}.html" class="link">\n  {sku}  </a></td>'
            f'<td class="grouped-item-cell-price">{price_html}</td><td>{form}</td>'
            f'<td class="grouped-item-spec"><table>{spec_rows(specs)}</table></td></tr>')


def page(title, rows, sku="FAM"):
    return (f'<html><head><title>{title}</title></head><body>'
            f'<h1 class="page-title"><span>{title}</span></h1>'
            f'<div class="value" >{sku}</div>'
            f'<table class="grouped-items" id="super-product-table"><thead><tr><th>Name</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>'
            f'<button title="Add to Quote" data-amquote-js="addto-button"></button></body></html>')


PCX = {"Material": "BK7", "Design Wavelength": "546.1nm", "Coating": "Uncoated",
       "Clear aperture": "90% of the diameter", "Diameter φD": "φ20mm", "Focal length f": "70mm",
       "Edge thickness te": "2mm", "Center thickness tc": "3.4mm", "Back focal length fb": "67.8mm",
       "Radius of curvature  r": "36.33mm"}


def fam_of(html, url=FAMILY_URL):
    return O.family_info(url, html), O.parse_family(html)


def test_parse_family_rows_and_quote_detection():
    html = page("N-BK7, Plano Convex Lenses (Uncoated)",
                [row("SLB-20-70P", 26.44, PCX), row("SLB-99-1P", None, PCX, cart=False)])
    fam, rows = fam_of(html)
    assert fam["category"] == "lens" and fam["subtype"] == "plano-convex" and fam["sku"] == "FAM"
    assert [r["sku"] for r in rows] == ["SLB-20-70P", "SLB-99-1P"]
    assert rows[0]["price"] == 26.44 and rows[0]["cart"] and rows[0]["specs"]["focal length f"] == "70mm"
    # the page-level "Add to Quote" button after the table must not leak into the last row
    assert not rows[1]["cart"] and rows[1]["price"] in (None, 0.0)


def test_plano_convex_verified_by_trace():
    fam, rows = fam_of(page("N-BK7, Plano Convex Lenses (Uncoated)", [row("SLB-20-70P", 26.44, PCX)]))
    part = O.import_row(rows[0], fam)
    assert part.id == "optosigma:SLB-20-70P" and part.offer.currency == "USD"
    assert part.offer.unit_price == 26.44 and part.offer.in_stock is True
    L = part.lens
    assert L.surfaces[0].radius_mm == 36.33 and L.surfaces[1].radius_mm is None
    assert L.surfaces[0].material == "N-BK7" and L.clear_aperture_mm == 18.0
    ch = part.checks["prescription"]
    assert ch["passed"] and abs(ch["efl_traced_mm"] - 70) < 0.5 and abs(ch["bfl_traced_mm"] - 67.8) < 0.3
    assert part.coating.kind == "uncoated"


def test_quote_only_row_skipped():
    fam, rows = fam_of(page("N-BK7, Plano Convex Lenses", [row("SLB-99-1P", None, PCX, cart=False)]))
    with pytest.raises(Skip, match="request-a-quote"):
        O.import_row(rows[0], fam)
    fam, rows = fam_of(page("N-BK7, Plano Convex Lenses", [row("SLB-99-2P", 10.0, PCX, cart=False)]))
    with pytest.raises(Skip, match="request-a-quote"):
        O.import_row(rows[0], fam)


def test_wrong_bfl_or_efl_refused():
    bad = dict(PCX, **{"Back focal length fb": "60mm"})
    fam, rows = fam_of(page("N-BK7, Plano Convex Lenses", [row("X-1", 10, bad)]))
    with pytest.raises(Skip, match="BFL"):
        O.import_row(rows[0], fam)
    bad = dict(PCX, **{"Focal length f": "75mm"})
    fam, rows = fam_of(page("N-BK7, Plano Convex Lenses", [row("X-2", 10, bad)]))
    with pytest.raises(Skip, match="EFL"):
        O.import_row(rows[0], fam)


def test_missing_radius_refused():
    s = {k: v for k, v in PCX.items() if not k.startswith("Radius")}
    fam, rows = fam_of(page("Calcium Fluoride Plano Convex Lenses", [row("X-3", 10, s)]))
    with pytest.raises(Skip, match="radius"):
        O.import_row(rows[0], fam)


def test_biconcave_negative_focal_length():
    # N-BK7 at 546.1 nm: R=-/+51.4, tc=2 -> f ~ -49.6
    from optoparts import materials
    n = materials.n("N-BK7", 546.1)
    R, tc = 51.4, 2.0
    f = -1 / ((n - 1) * (2 / R + (n - 1) * tc / (n * R * R)))
    bfl = f * (1 - (n - 1) * tc / (n * -R))
    s = {"Material": "BK7", "Design Wavelength": "546.1nm", "Diameter φD": "φ20mm",
         "Focal length f": f"{abs(f):.1f}mm", "Center thickness tc": "2mm",
         "Back focal length fb": f"{abs(bfl):.1f}mm", "Radius of curvature r": "51.4mm",
         "Coating": "Broadband Multilayer antireflection coating", "Wavelength range of Antireflection Coating": "400 - 700nm"}
    fam, rows = fam_of(page("N-BK7, BiConcave Lenses (AR 400-700nm)", [row("SLB-20-50NM", 30, s)]),
                       url="https://www.optosigma.com/us_en/optics/lenses/x/n-bk7-biconcave-lenses-ar-400-700nm.html")
    part = O.import_row(rows[0], fam)
    assert part.lens.lens_type == "bi-concave" and part.lens.efl_mm < 0
    assert part.lens.surfaces[0].radius_mm == -51.4 and part.lens.surfaces[1].radius_mm == 51.4
    assert part.coating.kind == "broadband-AR" and part.coating.bands[0].min_nm == 400


def test_centre_thickness_from_edge_thickness():
    s = {"Material": "ZnSe Crystal", "Design Wavelength": "10.6μm", "Diameter": "φ30mm",
         "Lens type": "Plano convex", "Focal length f": "100mm", "Edge thickness te": "2.2mm",
         "Back focal length fb": "98.8mm", "Radius of curvature r": "140.3mm"}
    fam, rows = fam_of(page("Single Lenses for CO² Lasers", [row("SLZS-30-100PCO2", 992, s)]),
                       url="https://www.optosigma.com/us_en/optics/lenses/ir-lenses/single-lenses-for-coa2-lasers.html")
    part = O.import_row(rows[0], fam)
    assert part.lens.materials == ["ZNSE"] and part.lens.design_wavelength_nm == 10600
    assert "tc computed from te" in part.checks["prescription"]["source"]


def test_doublet_and_meniscus_without_radii_refused():
    s = {"Material": "BK7, SF2", "Design Wavelength": "486.1nm, 546.1nm, 656.3nm",
         "Diameter φD": "φ10mm", "Focal length f": "40mm", "Back focal length fb": "37.5mm"}
    fam, rows = fam_of(page("VIS Achromatic Doublets", [row("DLB-10-40PM", 50, s)]),
                       url="https://www.optosigma.com/us_en/optics/lenses/achromatic-lenses/achromatic-doublets.html")
    with pytest.raises(Skip, match="doublet"):
        O.import_row(rows[0], fam)


def test_mounted_lens_refused():
    s = dict(PCX, **{"Material of frame": "Aluminum"})
    fam, rows = fam_of(page("Excimer Laser Focusing Lenses", [row("ETL-30-60P", 50, s)]),
                       url="https://www.optosigma.com/us_en/optics/lenses/laser-focusing-lenses/excimer.html")
    with pytest.raises(Skip, match="frame"):
        O.import_row(rows[0], fam)


MIRROR_URL = "https://www.optosigma.com/us_en/optics/mirrors/curved-mirrors/aluminum-concave-mirror-substrates-protective-coated.html"


def test_concave_mirror_roc_vs_f():
    s = {"Material": "BK7", "Coating": "Al+MgF 2", "Clear aperture": "85% of the diameter",
         "Diameter φD": "φ25mm", "Center thickness tc": "4.8mm", "Radius of curvature r": "500mm",
         "Focal length f": "250mm", "Spherical surface accuracy": "λ/2"}
    fam, rows = fam_of(page("Aluminum Concave Mirror Substrates Protective Coated", [row("TCA-25C05-500", 125, s)]),
                       url=MIRROR_URL)
    part = O.import_row(rows[0], fam)
    m = part.mirror
    assert part.category == "mirror" and m.shape == "concave" and m.roc_mm == 500 and m.efl_mm == 250
    assert m.substrate == "N-BK7" and m.clear_aperture_mm == 21.25 and m.thickness_mm == 4.8
    assert part.coating.kind == "protected-aluminum" and part.checks["roc_vs_stated_f"]["passed"]
    bad = dict(s, **{"Focal length f": "200mm"})
    fam, rows = fam_of(page("Aluminum Concave Mirror Substrates", [row("TCA-X", 125, bad)]), url=MIRROR_URL)
    with pytest.raises(Skip, match="ROC inconsistent"):
        O.import_row(rows[0], fam)


def test_uncoated_substrate_and_square_mirror_refused():
    s = {"Material": "BK7", "Coating": "Uncoated", "Diameter φD": "φ25mm", "Radius of curvature r": "500mm",
         "Focal length f": "250mm"}
    fam, rows = fam_of(page("Concave Mirror Substrates", [row("TCBS-1", 50, s)]), url=MIRROR_URL)
    with pytest.raises(Skip, match="uncoated"):
        O.import_row(rows[0], fam)
    s = {"Material": "BK7", "Coating": "Al+MgF2", "Optics size": "30×30mm", "Thickness t": "5mm"}
    fam, rows = fam_of(page("Aluminum Mirrors (Square)", [row("TFA-S", 50, s)]),
                       url="https://www.optosigma.com/us_en/products/optics/mirrors/aluminum-mirrors-square.html")
    with pytest.raises(Skip, match="non-circular"):
        O.import_row(rows[0], fam)


def test_flat_dielectric_mirror_bands_and_aoi():
    s = {"Material": "Synthetic Fused Silica", "Coating": "Dielectric multi-layer coating",
         "Incident angle": "45°±3°", "Surface flatness": "λ/10", "Wavelength range": "532nm",
         "Diameter φD": "φ25.4mm", "Thickness t": "5mm", "Reflectance": "＞99.5%"}
    fam, rows = fam_of(page("90-Degree, Laser Line Mirrors", [row("TFM-25.4C05-532", 140, s)]),
                       url="https://www.optosigma.com/us_en/products/optics/mirrors/laser-line-mirrors.html")
    part = O.import_row(rows[0], fam)
    assert part.mirror.shape == "flat" and part.mirror.substrate == "FUSED_SILICA"
    assert part.coating.aoi_deg == (42.0, 48.0)
    b = part.coating.bands[0]
    assert (b.min_nm, b.max_nm, b.spec) == (532, 532, "R>99.5%")


def test_value_parsers():
    assert O.mm_value("φ25.4mm") == 25.4 and O.mm_value("−53.09ｍm") == -53.09 and O.mm_value("mm") is None
    assert O.mm_value("30×30mm") is None
    assert O.wavelengths_nm("10.6μm") == [10600.0]
    assert O.resolve_material("Sillcon (Si)") == "SI" and O.resolve_material("Optical CaF 2 Crystal") == "CAF2"
    assert O.resolve_material("Synthetic fused silica for Excimer Laser") == "FUSED_SILICA"
    assert O.parse_aoi("0° - 20°") == (0, 20) and O.parse_aoi("0°") == (0, 0)
    assert O._band("R≧Ave.97.5%(450～2000nm)") == (450, 2000)


ROBOTS = """User-agent: *
Allow: /
Disallow: /*.php$
Disallow: /catalog/
Disallow: /*/search/
Disallow: /*?dir*
Disallow: /*?*product_list_order=
"""


def test_robots_rules():
    rules = O.parse_robots(ROBOTS, "optoparts/0.1")
    ok = lambda u: O.robots_allowed("https://www.optosigma.com" + u, rules)  # noqa: E731
    assert ok("/us_en/optics/lenses.html") and ok("/pub/media/sitemap/sitemap.xml")
    assert ok("/us_en/x.html?p=2") and ok("/media/catalog/product/a.jpg")
    assert not ok("/catalog/product/view/id/1") and not ok("/index.php")
    assert not ok("/us_en/x.html?dir=asc") and not ok("/us_en/x.html?a=1&product_list_order=price")
    assert not ok("/us_en/search/foo")


def test_robots_refusal_before_fetch(monkeypatch):
    calls = []
    monkeypatch.setattr(O, "_RULES", O.parse_robots(ROBOTS))
    monkeypatch.setattr(O.http, "fetch", lambda *a, **k: calls.append(a) or b"")
    with pytest.raises(Skip, match="robots"):
        O.get("https://www.optosigma.com/catalog/product/view/id/1")
    with pytest.raises(Skip, match="robots"):
        O.get("https://www.thorlabs.com/x")
    assert calls == []


def test_discovery_filters():
    assert O.exclusion_reason("https://www.optosigma.com/us_en/optics/lenses/cylindrical-lenses/x.html")
    assert O.exclusion_reason("https://www.optosigma.com/us_en/opto-mechanical-components-2/lens-mounts.html")
    assert O.exclusion_reason(FAMILY_URL) is None
    assert O.classify_family("Round Aluminum-Coated Mirrors", "https://x/us_en/m.html") == ("mirror", "flat")
    assert O.classify_family("Aluminum Concave Mirror Substrates", MIRROR_URL) == ("mirror", "concave")
    assert O.classify_family("90 deg Off-Axis Parabolic Mirrors", "https://x/oap.html")[0] == "other"
