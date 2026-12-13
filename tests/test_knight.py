"""Knight Optical importer: network-free tests on synthetic category tables in the shop's format."""
from unittest import mock

import pytest

from optoparts import http
from optoparts.importers import knight as K
from optoparts.importers.base import Skip


def table(heads, rows, title="Concave Mirrors", total=None):
    th = "".join(f'<td class="sortable">{h}</td>' for h in ["Name", *heads, "Price"]) + '<td>Buy</td>'
    trs = []
    for i, (sku, cells, price, cur) in enumerate(rows):
        tds = "".join(f"<td onclick=\"x\">{c}</td>" for c in cells)
        price_td = (f'<td class="request-btn"><span data-price-amount="{price}" data-price-type="finalPrice">'
                    f'<span class="price">{cur}{price:.2f}</span></span></td>') if price else '<td class="request-btn">Request a quote</td>'
        form = (f'<td><form data-role="tocart-form" data-product-sku="{sku}" action="https://www.knightoptical.com/stock/checkout/cart/add/uenc/x/product/{i}/" method="post">'
                '<button type="submit" title="Add"><span>Add</span></button></form></td>') if price else "<td></td>"
        trs.append(f'<tr><!--<td><a href="https://www.knightoptical.com/stock/old">OLD</a></td>-->'
                   f'<td><a class="product-sku" href="https://www.knightoptical.com/stock/{sku.lower()}">{sku}</a></td>'
                   f"{tds}{price_td}{form}</tr>")
    n = total or len(rows)
    return (f'<html><h1 class="h2" data-role="title">{title}</h1><p>Items 1 - {len(rows)} of {n}</p>'
            f'<table><thead>{th}</thead><tbody>{"".join(trs)}</tbody></table></html>')


CONCAVE = ["Wavelength range (nm)", "Coating", "Focal Length (mm)", "Diameter (mm)", "Radius (mm)"]
PLANE = ["Wavelength range (nm)", "Coating", "Diameter (mm)", "Length (mm)", "Width (mm)", "Thickness (mm)"]
LENS = ["Material", "Diameter (mm)", "Focal Length (mm)", "Coating"]


def walk(url, pages: dict):
    def fake_get(u, max_age_s=None):
        return pages[u]
    with mock.patch.object(K, "get", side_effect=fake_get):
        return dict(K.walk(url))


def test_concave_mirrors_roc_checked_against_focal_length():
    url = "https://www.knightoptical.com/stock/optical-mirrors/concave-mirrors"
    page = table(CONCAVE, [("MCQ2525", ["450-650", "Ali/SiO2 (88% visible)", "25", "25", "50"], 39.34, "US$"),
                           ("MCQ9999", ["450-650", "Ali/SiO2 (88% visible)", "25", "25", "70"], 39.34, "US$"),
                           ("MCQ0001", ["450-650", "Ali/SiO2 (88% visible)", "25", "25", "50"], None, "")])
    out = walk(url, {url: page})
    p = out["MCQ2525"]()
    assert p.id == "knight:MCQ2525" and p.offer.currency == "USD" and p.offer.unit_price == 39.34
    assert p.mirror.shape == "concave" and p.mirror.roc_mm == 50 and p.mirror.efl_mm == 25
    assert p.checks["roc_vs_stated_f"]["passed"]
    assert p.coating.kind == "protected-aluminum" and (p.coating.bands[0].min_nm, p.coating.bands[0].max_nm) == (450, 650)
    with pytest.raises(Skip, match="inconsistent"):
        out["MCQ9999"]()
    with pytest.raises(Skip, match="no online price"):
        out["MCQ0001"]()


def test_plane_mirrors_round_rectangular_gbp_and_unquantified_band():
    url = "https://www.knightoptical.com/stock/optical-mirrors/plane-mirrors"
    page = table(PLANE, [("MGI1511", ["700-1064", "Dielectric (98% NIR)", "15", "", "", "3"], 47.68, "£"),
                         ("MGI2507", ["700-1064", "Dielectric (>98% NIR)", "", "25", "15", "3"], 48.09, "£"),
                         ("MEG1002", ["750-FAR IR", "Gold (97%@750-FAR IR)", "", "10", "10", "3"], 27.94, "£")],
                 title="Plane Mirrors")
    out = walk(url, {url: page})
    a, b, c = out["MGI1511"](), out["MGI2507"](), out["MEG1002"]()
    assert a.offer.currency == "GBP" and a.mirror.outline == "round" and a.mirror.diameter_mm == 15
    assert a.mirror.thickness_mm == 3 and a.coating.kind == "dielectric" and a.coating.bands[0].spec == "R~98%"
    assert b.mirror.outline == "rectangular" and (b.mirror.width_mm, b.mirror.height_mm) == (25, 15)
    assert b.coating.bands[0].spec == "R>98%"
    assert c.coating.kind == "gold" and c.coating.bands == []      # 'FAR IR' is not a number: no band


def test_lenses_without_radius_or_thickness_are_unverifiable():
    url = "https://www.knightoptical.com/stock/optical-lenses/planoconvex-lenses"
    page = table(LENS, [("LPV2512", ["N-BK7 or equivalent", "12.5", "25.0", "Uncoated"], 17.60, "£")],
                 title="Planoconvex Lenses")
    product = ('<table><tr><th class="col label" scope="row">Focal Length (mm)</th><td class="col data">25.0</td></tr>'
               '<tr><th class="col label" scope="row">Material</th><td class="col data">N-BK7 or equivalent</td></tr></table>')
    out = walk(url, {url: page, "https://www.knightoptical.com/stock/lpv2512": product})
    with pytest.raises(Skip, match=r"unverifiable prescription.*N-BK7 or equivalent"):
        out["LPV2512"]()


def test_category_tree_and_out_of_scope():
    root = "https://www.knightoptical.com/stock/optical-mirrors"
    idx = (f'<h1 data-role="title">Optical Mirrors</h1><a href="{root}/concave-mirrors">c</a>'
           f'<a href="{root}/elliptical-mirrors">e</a>')
    conc = table(CONCAVE, [("MCQ2525", ["450-650", "Ali/SiO2 (88% visible)", "25", "25", "50"], 39.34, "US$")])
    ell = table(CONCAVE, [], title="Elliptical Mirrors")
    out = walk(root, {root: idx, f"{root}/concave-mirrors": conc, f"{root}/elliptical-mirrors": ell})
    assert "MCQ2525" in out
    with pytest.raises(Skip, match="out of scope"):
        out[f"category:{root}/elliptical-mirrors"]()


def test_robots_cart_paths_disallowed(monkeypatch):
    K._RULES = None
    robots = b"User-agent: *\nAllow: /\nDisallow: /cart/\nDisallow: /checkout/\n"
    monkeypatch.setattr(http, "fetch", lambda url, **kw: robots)
    with pytest.raises(Skip, match="robots"):
        K.get("https://www.knightoptical.com/checkout/x")
    assert K.get("https://www.knightoptical.com/stock/optical-lenses") == robots.decode()
    K._RULES = None
    assert http.HOST_DELAYS[K.HOST] >= 10


BICONVEX = ["Material", "Diameter (mm)", "Focal Length (mm)", "Back Focal Length (mm)", "Centre Thickness (mm)",
            "Edge Thickness (mm)", "Coating"]
IR = ["Form", "Focal Length (mm)", "Diameter (mm)", "Radius 1 (mm)", "Radius 2 (mm)", "Centre Thickness (mm)",
      "Edge Thickness (mm)", "Material"]
SPEC_587 = "<div>Material: Focal Length (@ 587nm): Centre Thickness: UV grade fused silica ± 2.0%</div>"
SPEC_IR = "<div>Material: ROC: Focal Length: Zinc Selenide ± 0.2mm nominal measured at 10.6 micron</div>"


def test_biconvex_radius_derived_only_with_independent_bfl_and_et():
    url = "https://www.knightoptical.com/stock/optical-lenses/biconvex-lenses"
    rows = [("LXS0166", ["UVFS", "12.7", "12.7", "10.7", "5.3", "1.1", "AR < 2% @ 340-700nm"], 61.3, "US$"),
            ("LXS0167", ["UVFS", "12.7", "12.7", "9.0", "5.3", "", "Uncoated"], 61.3, "US$"),
            ("LXS0168", ["UVFS", "12.7", "12.7", "", "5.3", "", "Uncoated"], 61.3, "US$")]
    pages = {url: table(BICONVEX, rows, title="Biconvex Lenses")}
    pages.update({f"https://www.knightoptical.com/stock/{s.lower()}": SPEC_587 for s, *_ in rows})
    out = walk(url, pages)
    with mock.patch.object(K, "get", side_effect=lambda u, max_age_s=None: pages[u]):
        p = out["LXS0166"]()
        ch = p.checks["prescription"]
        assert p.lens.lens_type == "bi-convex" and p.lens.design_wavelength_nm == 587
        assert p.lens.surfaces[0].radius_mm == -p.lens.surfaces[1].radius_mm
        assert set(ch["independent_checks"]) == {"edge thickness", "BFL"} and "derived" in ch["method"]
        assert p.coating.bands[0].min_nm == 340 and p.coating.bands[0].spec == "R<2%"
        with pytest.raises(Skip, match="BFL"):
            out["LXS0167"]()
        with pytest.raises(Skip, match="unverifiable prescription"):
            out["LXS0168"]()


def test_stated_radii_ir_lens_and_barium_fluoride_refused():
    url = "https://www.knightoptical.com/stock/optical-lenses/infared-lenses"
    rows = [("LZN2525", ["Planoconvex", "249.5", "25.4", "350", "Plano", "2.2", "2.0", "Zinc Selenide"], 421.87, "US$"),
            ("LZN9999", ["Planoconvex", "260", "25.4", "350", "Plano", "2.2", "2.0", "Zinc Selenide"], 421.87, "US$"),
            ("LBF0001", ["Planoconvex", "100", "25.4", "47", "Plano", "3", "", "Barium Fluoride"], 100.0, "US$")]
    pages = {url: table(IR, rows, title="UV & IR Lenses")}
    pages.update({f"https://www.knightoptical.com/stock/{s.lower()}": SPEC_IR for s, *_ in rows})
    out = walk(url, pages)
    with mock.patch.object(K, "get", side_effect=lambda u, max_age_s=None: pages[u]):
        p = out["LZN2525"]()
        assert p.lens.surfaces[0].radius_mm == 350 and p.lens.surfaces[0].material == "ZNSE"
        assert p.lens.design_wavelength_nm == 10600 and "stated radii" in p.checks["prescription"]["method"]
        with pytest.raises(Skip, match="EFL"):
            out["LZN9999"]()
        with pytest.raises(Skip, match="BaF2"):
            out["LBF0001"]()
